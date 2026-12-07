package services

import (
	"context"
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"

	"github.com/lingster/go-rest-template/backend/config"
)

// Checkout modes accepted by CreateCheckoutSession.
const (
	CheckoutModePayment      = "payment"
	CheckoutModeSubscription = "subscription"
)

// ErrInvalidCheckout marks a checkout request that can never succeed as configured (a caller/config
// mistake, as opposed to a Stripe outage).
var ErrInvalidCheckout = errors.New("invalid checkout")

// webhookTolerance is how far a webhook timestamp may drift from the clock (Stripe's default is 5 min).
const webhookTolerance = 5 * time.Minute

// StripeCheckoutParams configures a hosted Stripe Checkout Session. Either PriceID or Amount (minor
// units, with Currency and ProductName) must be set; subscriptions require PriceID.
type StripeCheckoutParams struct {
	Mode              string
	PriceID           string
	Amount            int
	Currency          string
	ProductName       string
	CustomerEmail     string
	ClientReferenceID string
	SuccessURL        string
	CancelURL         string
	Metadata          map[string]string
}

// StripeCheckoutSession is the subset of Stripe's Checkout Session we use.
type StripeCheckoutSession struct {
	ID                string            `json:"id"`
	URL               string            `json:"url"`
	PaymentIntent     string            `json:"payment_intent"`
	PaymentStatus     string            `json:"payment_status"`
	Status            string            `json:"status"`
	Mode              string            `json:"mode"`
	ClientReferenceID string            `json:"client_reference_id"`
	AmountTotal       int               `json:"amount_total"`
	Metadata          map[string]string `json:"metadata"`
	Mock              bool              `json:"-"`
}

// StripeEvent is a parsed Stripe webhook event.
type StripeEvent struct {
	ID   string `json:"id"`
	Type string `json:"type"`
	Data struct {
		Object json.RawMessage `json:"object"`
	} `json:"data"`
}

// StripeClient talks to Stripe's REST API (or simulates Checkout in dev mock mode).
type StripeClient struct {
	secretKey     string
	webhookSecret string
	baseURL       string
	mockMode      bool
	httpClient    *http.Client
}

// NewStripeClient creates a StripeClient from config.
func NewStripeClient(cfg *config.Config) *StripeClient {
	return &StripeClient{
		secretKey:     cfg.StripeSecretKey,
		webhookSecret: cfg.StripeWebhookSecret,
		baseURL:       strings.TrimRight(cfg.StripeAPIBaseURL, "/"),
		mockMode:      cfg.StripeMockMode,
		httpClient:    &http.Client{Timeout: 20 * time.Second},
	}
}

// Enabled reports whether real Stripe keys are configured.
func (s *StripeClient) Enabled() bool { return s.secretKey != "" }

// MockMode reports whether the local mock checkout is active (never alongside a real key).
func (s *StripeClient) MockMode() bool { return !s.Enabled() && s.mockMode }

// CreateCheckoutSession opens a hosted Stripe Checkout session, or in mock mode returns a session whose
// URL is the success URL, so the whole flow can be exercised without Stripe.
func (s *StripeClient) CreateCheckoutSession(ctx context.Context, p StripeCheckoutParams) (*StripeCheckoutSession, error) {
	if p.Mode == "" {
		p.Mode = CheckoutModePayment
	}
	if err := p.validate(); err != nil {
		return nil, err
	}
	if s.MockMode() {
		id := "cs_test_mock_" + RandomToken(12)
		return &StripeCheckoutSession{ID: id, URL: withSessionID(p.SuccessURL, id), Mode: p.Mode, Mock: true}, nil
	}
	if !s.Enabled() {
		return nil, errors.New("stripe is not configured (set STRIPE_SECRET_KEY)")
	}
	var out StripeCheckoutSession
	if err := s.doForm(ctx, http.MethodPost, "/v1/checkout/sessions", p.form(), &out); err != nil {
		return nil, err
	}
	return &out, nil
}

func (p StripeCheckoutParams) validate() error {
	switch p.Mode {
	case CheckoutModePayment:
		if p.PriceID == "" && p.Amount <= 0 {
			return fmt.Errorf("%w: set STRIPE_PRICE_ID or STRIPE_AMOUNT", ErrInvalidCheckout)
		}
	case CheckoutModeSubscription:
		if p.PriceID == "" {
			return fmt.Errorf("%w: subscriptions need STRIPE_PRICE_ID", ErrInvalidCheckout)
		}
	default:
		return fmt.Errorf("%w: unsupported mode %q", ErrInvalidCheckout, p.Mode)
	}
	return nil
}

func (p StripeCheckoutParams) form() url.Values {
	f := url.Values{}
	f.Set("mode", p.Mode)
	f.Set("success_url", p.SuccessURL)
	f.Set("cancel_url", p.CancelURL)
	f.Set("line_items[0][quantity]", "1")
	if p.PriceID != "" {
		f.Set("line_items[0][price]", p.PriceID)
	} else {
		cur := strings.ToLower(p.Currency)
		f.Set("line_items[0][price_data][currency]", cur)
		f.Set("line_items[0][price_data][unit_amount]", strconv.Itoa(p.Amount))
		f.Set("line_items[0][price_data][product_data][name]", p.ProductName)
	}
	if p.CustomerEmail != "" {
		f.Set("customer_email", p.CustomerEmail)
	}
	if p.ClientReferenceID != "" {
		f.Set("client_reference_id", p.ClientReferenceID)
	}
	for k, v := range p.Metadata {
		f.Set("metadata["+k+"]", v)
	}
	return f
}

// withSessionID appends session_id=<id> to a URL, keeping any existing query.
func withSessionID(raw, id string) string {
	u, err := url.Parse(raw)
	if err != nil {
		return raw
	}
	q := u.Query()
	q.Set("session_id", id)
	u.RawQuery = q.Encode()
	return u.String()
}

func (s *StripeClient) doForm(ctx context.Context, method, path string, form url.Values, dst interface{}) error {
	req, err := http.NewRequestWithContext(ctx, method, s.baseURL+path, strings.NewReader(form.Encode()))
	if err != nil {
		return err
	}
	req.SetBasicAuth(s.secretKey, "")
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	req.Header.Set("Stripe-Version", "2024-06-20")

	resp, err := s.httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("stripe request failed: %w", err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if err != nil {
		return err
	}
	if resp.StatusCode >= 400 {
		var serr struct {
			Error struct {
				Message string `json:"message"`
			} `json:"error"`
		}
		_ = json.Unmarshal(body, &serr)
		if serr.Error.Message != "" {
			return fmt.Errorf("stripe error (%d): %s", resp.StatusCode, serr.Error.Message)
		}
		return fmt.Errorf("stripe error (%d)", resp.StatusCode)
	}
	if dst != nil {
		return json.Unmarshal(body, dst)
	}
	return nil
}

// VerifyWebhook verifies Stripe's HMAC-SHA256 signature header (`t=...,v1=...`) against the raw payload,
// enforces the timestamp tolerance and parses the event.
func (s *StripeClient) VerifyWebhook(payload []byte, sigHeader string, now time.Time) (*StripeEvent, error) {
	if s.webhookSecret == "" {
		return nil, errors.New("STRIPE_WEBHOOK_SECRET is not configured")
	}
	var timestamp string
	var sigs []string
	for _, part := range strings.Split(sigHeader, ",") {
		kv := strings.SplitN(strings.TrimSpace(part), "=", 2)
		if len(kv) != 2 {
			continue
		}
		switch kv[0] {
		case "t":
			timestamp = kv[1]
		case "v1":
			sigs = append(sigs, kv[1])
		}
	}
	if timestamp == "" || len(sigs) == 0 {
		return nil, errors.New("missing stripe signature parts")
	}
	ts, err := strconv.ParseInt(timestamp, 10, 64)
	if err != nil {
		return nil, errors.New("invalid stripe signature timestamp")
	}
	if age := now.Sub(time.Unix(ts, 0)); age > webhookTolerance || age < -webhookTolerance {
		return nil, errors.New("stripe webhook timestamp outside tolerance")
	}
	expected := SignStripePayload(s.webhookSecret, timestamp, payload)
	valid := false
	for _, sig := range sigs {
		if hmac.Equal([]byte(sig), []byte(expected)) {
			valid = true
			break
		}
	}
	if !valid {
		return nil, errors.New("invalid stripe webhook signature")
	}
	var evt StripeEvent
	if err := json.Unmarshal(payload, &evt); err != nil {
		return nil, fmt.Errorf("parse stripe event: %w", err)
	}
	return &evt, nil
}

// SignStripePayload returns the hex v1 signature Stripe sends for a payload at a unix timestamp
// (also used by tests to build valid webhook requests).
func SignStripePayload(secret, timestamp string, payload []byte) string {
	mac := hmac.New(sha256.New, []byte(secret))
	mac.Write([]byte(timestamp))
	mac.Write([]byte("."))
	mac.Write(payload)
	return hex.EncodeToString(mac.Sum(nil))
}
