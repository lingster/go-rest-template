package services

import (
	"context"
	"encoding/json"
	"errors"
	"log"
	"net/http"
	"time"

	"github.com/lingster/go-rest-template/backend/apperr"
	"github.com/lingster/go-rest-template/backend/config"
	"github.com/lingster/go-rest-template/backend/dto"
	"github.com/lingster/go-rest-template/backend/models"
)

// StripeEventHandler reacts to one verified Stripe event type. Return an error only for real failures
// (database down, ...): it becomes a non-2xx response so Stripe retries.
type StripeEventHandler func(ctx context.Context, evt *StripeEvent) error

// BillingService is the optional Stripe integration: checkout sessions for signed-in users and
// verified webhook dispatch. Everything is inert (503 billing_disabled) until Stripe is configured.
type BillingService struct {
	cfg      *config.Config
	stripe   *StripeClient
	audit    *AuditService
	handlers map[string]StripeEventHandler
}

// NewBillingService creates the service. Register app-specific webhook handling with On.
func NewBillingService(cfg *config.Config, stripe *StripeClient, audit *AuditService) *BillingService {
	return &BillingService{cfg: cfg, stripe: stripe, audit: audit, handlers: map[string]StripeEventHandler{}}
}

// On registers the handler for a Stripe event type (e.g. "checkout.session.completed"), replacing any
// previous one. Call it while wiring the container, before serving requests.
func (b *BillingService) On(eventType string, h StripeEventHandler) { b.handlers[eventType] = h }

// Enabled reports whether billing endpoints are active (real keys or mock mode).
func (b *BillingService) Enabled() bool { return b.cfg.BillingEnabled() }

// Config is the public billing configuration (the publishable key is not a secret).
func (b *BillingService) Config() dto.BillingConfigResponse {
	if !b.Enabled() {
		return dto.BillingConfigResponse{}
	}
	return dto.BillingConfigResponse{
		Enabled:        true,
		Mock:           b.stripe.MockMode(),
		PublishableKey: b.cfg.StripePublishableKey,
		Subscriptions:  b.cfg.StripePriceID != "",
	}
}

// Checkout creates a hosted checkout session for the user and returns its URL. Price and amount come
// from server config, never from the client.
func (b *BillingService) Checkout(ctx context.Context, u *models.User, req *dto.CheckoutRequest) (*dto.CheckoutResponse, error) {
	if !b.Enabled() {
		return nil, apperr.BillingDisabled()
	}
	mode := req.Mode
	if mode == "" {
		mode = CheckoutModePayment
	}
	front := b.cfg.FrontendURL + "/billing"
	sess, err := b.stripe.CreateCheckoutSession(ctx, StripeCheckoutParams{
		Mode:              mode,
		PriceID:           b.cfg.StripePriceID,
		Amount:            b.cfg.StripeAmount,
		Currency:          b.cfg.StripeCurrency,
		ProductName:       b.cfg.StripeProductName,
		CustomerEmail:     u.Email,
		ClientReferenceID: u.ID,
		SuccessURL:        front + "?checkout=success",
		CancelURL:         front + "?checkout=cancelled",
		Metadata:          map[string]string{"user_id": u.ID},
	})
	if err != nil {
		return nil, b.checkoutError(err)
	}
	b.audit.Log(ctx, "billing.checkout_created", u.ID, u.ID, map[string]string{"session_id": sess.ID, "mode": mode})
	return &dto.CheckoutResponse{SessionID: sess.ID, URL: sess.URL}, nil
}

// checkoutError separates caller/config mistakes from upstream failures.
func (b *BillingService) checkoutError(err error) error {
	if errors.Is(err, ErrInvalidCheckout) {
		return apperr.Validation(map[string]string{"mode": err.Error()})
	}
	log.Printf("stripe checkout failed: %v", err)
	return apperr.New(http.StatusBadGateway, "billing_unavailable", "Could not start checkout, try again later")
}

// HandleWebhook verifies the signature and dispatches the event. Unknown or unhandled event types are
// acknowledged (nil -> HTTP 200) so Stripe does not retry them; only a bad signature (401), disabled
// billing (503) or a failing handler (error -> 5xx) return non-2xx.
func (b *BillingService) HandleWebhook(ctx context.Context, payload []byte, sigHeader string) error {
	if b.cfg.StripeWebhookSecret == "" {
		return apperr.BillingDisabled()
	}
	evt, err := b.stripe.VerifyWebhook(payload, sigHeader, time.Now())
	if err != nil {
		return apperr.Unauthorized(err.Error())
	}
	h, ok := b.handlers[evt.Type]
	if !ok {
		log.Printf("stripe webhook: ignoring %s (%s)", evt.Type, evt.ID)
		return nil
	}
	return h(ctx, evt)
}

// DecodeCheckoutSession parses the object of a checkout.session.* event.
func DecodeCheckoutSession(evt *StripeEvent) (*StripeCheckoutSession, error) {
	var s StripeCheckoutSession
	if err := json.Unmarshal(evt.Data.Object, &s); err != nil {
		return nil, err
	}
	return &s, nil
}
