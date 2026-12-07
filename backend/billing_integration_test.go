package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/lingster/go-rest-template/backend/config"
	"github.com/lingster/go-rest-template/backend/container"
	"github.com/lingster/go-rest-template/backend/services"
)

const billingWebhookSecret = "whsec_integration"

// withBilling swaps in a BillingService built from the test config plus mutate, restoring it afterwards.
// (The suite shares one app, whose default config has billing off.)
func withBilling(t *testing.T, mutate func(*config.Config)) *services.BillingService {
	t.Helper()
	c := container.Get()
	cfg := *c.Cfg
	mutate(&cfg)
	prev := c.Billing
	c.Billing = services.NewBillingService(&cfg, services.NewStripeClient(&cfg), c.Audit)
	t.Cleanup(func() { c.Billing = prev })
	return c.Billing
}

func mockBilling(cfg *config.Config) {
	cfg.StripeMockMode = true
	cfg.StripeAmount, cfg.StripeCurrency, cfg.StripeProductName = 1500, "usd", "Pro"
	cfg.StripeWebhookSecret = billingWebhookSecret
	cfg.StripePublishableKey = "pk_test_public"
}

func postWebhook(t *testing.T, payload []byte, sigHeader string) resp {
	t.Helper()
	req := httptest.NewRequest(http.MethodPost, "/api/v1/webhooks/stripe", bytes.NewReader(payload))
	req.Header.Set("Content-Type", "application/json")
	if sigHeader != "" {
		req.Header.Set("Stripe-Signature", sigHeader)
	}
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, req)
	r := resp{Status: rec.Code, Header: rec.Header(), Raw: rec.Body.Bytes()}
	_ = json.Unmarshal(r.Raw, &r.Body)
	return r
}

func signedStripeEvent(eventType, objectID string) ([]byte, string) {
	payload, _ := json.Marshal(map[string]interface{}{
		"id": "evt_" + objectID, "type": eventType,
		"data": map[string]interface{}{"object": map[string]interface{}{"id": objectID}},
	})
	ts := strconv.FormatInt(time.Now().Unix(), 10)
	return payload, "t=" + ts + ",v1=" + services.SignStripePayload(billingWebhookSecret, ts, payload)
}

func TestBillingDisabledByDefault(t *testing.T) {
	_, access, _ := newVerifiedUser(t, "bill-off")

	r := call(t, "GET", "/api/v1/billing/config", nil, "")
	expect(t, r, 200, "")
	if r.Body["enabled"] != false || r.Body["mock"] != false || r.str("publishable_key") != "" {
		t.Fatalf("billing must report disabled, got %s", r.Raw)
	}
	expect(t, call(t, "POST", "/api/v1/billing/checkout", map[string]string{}, access), 503, "billing_disabled")
	payload, sig := signedStripeEvent("checkout.session.completed", "cs_1")
	expect(t, postWebhook(t, payload, sig), 503, "billing_disabled")
}

func TestCheckoutRequiresSignIn(t *testing.T) {
	withBilling(t, mockBilling)
	expect(t, call(t, "POST", "/api/v1/billing/checkout", map[string]string{}, ""), 401, "unauthorized")
}

func TestMockCheckoutFlow(t *testing.T) {
	withBilling(t, mockBilling)
	_, access, _ := newVerifiedUser(t, "bill-mock")

	cfg := call(t, "GET", "/api/v1/billing/config", nil, "")
	expect(t, cfg, 200, "")
	if cfg.Body["enabled"] != true || cfg.Body["mock"] != true || cfg.str("publishable_key") != "pk_test_public" {
		t.Fatalf("unexpected billing config %s", cfg.Raw)
	}

	r := call(t, "POST", "/api/v1/billing/checkout", map[string]string{"mode": "payment"}, access)
	expect(t, r, 200, "")
	u, err := url.Parse(r.str("url"))
	if err != nil || u.Path != "/billing" || u.Query().Get("checkout") != "success" ||
		!strings.HasPrefix(u.Query().Get("session_id"), "cs_test_mock_") || u.Query().Get("session_id") != r.str("session_id") {
		t.Fatalf("mock checkout should return the success page, got %s", r.Raw)
	}
	// An empty body means the default mode.
	expect(t, call(t, "POST", "/api/v1/billing/checkout", nil, access), 200, "")
}

func TestCheckoutValidation(t *testing.T) {
	withBilling(t, mockBilling)
	_, access, _ := newVerifiedUser(t, "bill-val")
	expect(t, call(t, "POST", "/api/v1/billing/checkout", map[string]string{"mode": "setup"}, access), 422, "validation_error")
	// No STRIPE_PRICE_ID configured: subscriptions cannot start.
	expect(t, call(t, "POST", "/api/v1/billing/checkout", map[string]string{"mode": "subscription"}, access), 422, "validation_error")

	withBilling(t, func(c *config.Config) { mockBilling(c); c.StripePriceID = "price_123" })
	expect(t, call(t, "POST", "/api/v1/billing/checkout", map[string]string{"mode": "subscription"}, access), 200, "")

	// Neither a price nor an amount configured.
	withBilling(t, func(c *config.Config) { mockBilling(c); c.StripeAmount = 0 })
	expect(t, call(t, "POST", "/api/v1/billing/checkout", map[string]string{}, access), 422, "validation_error")
}

func TestStripeWebhook(t *testing.T) {
	billing := withBilling(t, mockBilling)
	var seen []string
	billing.On("checkout.session.completed", func(_ context.Context, evt *services.StripeEvent) error {
		sess, err := services.DecodeCheckoutSession(evt)
		if err != nil {
			return err
		}
		seen = append(seen, sess.ID)
		return nil
	})
	billing.On("invoice.paid", func(context.Context, *services.StripeEvent) error { return errors.New("database down") })

	payload, sig := signedStripeEvent("checkout.session.completed", "cs_ok")
	expect(t, postWebhook(t, payload, sig), 200, "")
	if len(seen) != 1 || seen[0] != "cs_ok" {
		t.Fatalf("handler not called with the session: %v", seen)
	}

	// Unknown event types are acknowledged so Stripe does not retry them.
	payload, sig = signedStripeEvent("charge.dispute.created", "dp_1")
	expect(t, postWebhook(t, payload, sig), 200, "")

	// Real failures are not 2xx, so Stripe retries.
	payload, sig = signedStripeEvent("invoice.paid", "in_1")
	if r := postWebhook(t, payload, sig); r.Status < 500 {
		t.Fatalf("handler failure must be a 5xx, got %d %s", r.Status, r.Raw)
	}

	// Bad or missing signature.
	payload, _ = signedStripeEvent("checkout.session.completed", "cs_forged")
	expect(t, postWebhook(t, payload, "t=1,v1=deadbeef"), 401, "unauthorized")
	expect(t, postWebhook(t, payload, ""), 401, "unauthorized")
	if len(seen) != 1 {
		t.Fatalf("forged event reached the handler: %v", seen)
	}
}

func TestWebhookNeedsSecret(t *testing.T) {
	withBilling(t, func(c *config.Config) { mockBilling(c); c.StripeWebhookSecret = "" })
	payload, sig := signedStripeEvent("checkout.session.completed", "cs_1")
	expect(t, postWebhook(t, payload, sig), 503, "billing_disabled")
}
