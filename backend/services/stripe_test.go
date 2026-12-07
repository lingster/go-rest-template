package services_test

import (
	"context"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strconv"
	"strings"
	"testing"
	"time"

	"github.com/lingster/go-rest-template/backend/config"
	"github.com/lingster/go-rest-template/backend/services"
)

const whSecret = "whsec_unit_test"

func stripeClient(cfg config.Config) *services.StripeClient { return services.NewStripeClient(&cfg) }

func signHeader(secret string, at time.Time, payload []byte) string {
	ts := strconv.FormatInt(at.Unix(), 10)
	return "t=" + ts + ",v1=" + services.SignStripePayload(secret, ts, payload)
}

func TestVerifyWebhook(t *testing.T) {
	c := stripeClient(config.Config{StripeWebhookSecret: whSecret})
	now := time.Now()
	payload := []byte(`{"id":"evt_1","type":"checkout.session.completed","data":{"object":{"id":"cs_1"}}}`)

	cases := []struct {
		name    string
		payload []byte
		header  string
		wantErr string
	}{
		{"valid", payload, signHeader(whSecret, now, payload), ""},
		{"valid among several v1", payload, signHeader(whSecret, now, payload) + ",v1=deadbeef", ""},
		{"wrong secret", payload, signHeader("whsec_other", now, payload), "invalid stripe webhook signature"},
		{"tampered payload", []byte(`{"id":"evt_2","type":"x"}`), signHeader(whSecret, now, payload), "invalid stripe webhook signature"},
		{"too old", payload, signHeader(whSecret, now.Add(-6*time.Minute), payload), "outside tolerance"},
		{"too far in the future", payload, signHeader(whSecret, now.Add(6*time.Minute), payload), "outside tolerance"},
		{"just inside tolerance", payload, signHeader(whSecret, now.Add(-4*time.Minute), payload), ""},
		{"empty header", payload, "", "missing stripe signature parts"},
		{"no v1", payload, "t=" + strconv.FormatInt(now.Unix(), 10), "missing stripe signature parts"},
		{"bad timestamp", payload, "t=abc,v1=00", "invalid stripe signature timestamp"},
		{"valid signature but not JSON", []byte("nope"), signHeader(whSecret, now, []byte("nope")), "parse stripe event"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			evt, err := c.VerifyWebhook(tc.payload, tc.header, now)
			if tc.wantErr == "" {
				if err != nil || evt == nil || evt.Type != "checkout.session.completed" {
					t.Fatalf("want a parsed event, got %v %v", evt, err)
				}
				return
			}
			if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("want error containing %q, got %v", tc.wantErr, err)
			}
		})
	}
}

func TestVerifyWebhookWithoutSecretFails(t *testing.T) {
	c := stripeClient(config.Config{})
	if _, err := c.VerifyWebhook([]byte("{}"), "t=1,v1=00", time.Now()); err == nil {
		t.Fatal("verification must fail when STRIPE_WEBHOOK_SECRET is unset")
	}
}

func TestMockCheckoutNeedsNoStripe(t *testing.T) {
	c := stripeClient(config.Config{StripeMockMode: true})
	s, err := c.CreateCheckoutSession(context.Background(), services.StripeCheckoutParams{
		PriceID: "price_1", SuccessURL: "http://localhost:5173/billing?checkout=success", CancelURL: "http://x/c"})
	if err != nil {
		t.Fatal(err)
	}
	if !s.Mock || !strings.HasPrefix(s.ID, "cs_test_mock_") {
		t.Fatalf("expected a mock session, got %+v", s)
	}
	u, _ := url.Parse(s.URL)
	if u.Path != "/billing" || u.Query().Get("checkout") != "success" || u.Query().Get("session_id") != s.ID {
		t.Fatalf("mock url should be the success url plus session_id, got %s", s.URL)
	}
}

func TestRealKeyDisablesMockMode(t *testing.T) {
	if stripeClient(config.Config{StripeSecretKey: "sk_test_x", StripeMockMode: true}).MockMode() {
		t.Fatal("a real key must win over mock mode")
	}
}

func TestCheckoutRejectsUnusableParams(t *testing.T) {
	c := stripeClient(config.Config{StripeMockMode: true})
	for name, p := range map[string]services.StripeCheckoutParams{
		"no price or amount":         {},
		"subscription without price": {Mode: "subscription", Amount: 500},
		"unknown mode":               {Mode: "setup", PriceID: "price_1"},
	} {
		if _, err := c.CreateCheckoutSession(context.Background(), p); !errors.Is(err, services.ErrInvalidCheckout) {
			t.Errorf("%s: want ErrInvalidCheckout, got %v", name, err)
		}
	}
}

func TestCheckoutCallsStripeWithForm(t *testing.T) {
	var got url.Values
	var user string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		got, _ = url.ParseQuery(string(body))
		user, _, _ = r.BasicAuth()
		if r.URL.Path != "/v1/checkout/sessions" || r.Method != http.MethodPost {
			t.Errorf("unexpected request %s %s", r.Method, r.URL.Path)
		}
		_, _ = w.Write([]byte(`{"id":"cs_test_1","url":"https://checkout.stripe.test/c/cs_test_1"}`))
	}))
	defer srv.Close()
	c := stripeClient(config.Config{StripeSecretKey: "sk_test_abc", StripeAPIBaseURL: srv.URL})

	s, err := c.CreateCheckoutSession(context.Background(), services.StripeCheckoutParams{
		Mode: "payment", Amount: 1500, Currency: "USD", ProductName: "Pro", CustomerEmail: "a@b.co",
		ClientReferenceID: "u1", SuccessURL: "http://s", CancelURL: "http://c", Metadata: map[string]string{"user_id": "u1"}})
	if err != nil {
		t.Fatal(err)
	}
	if s.URL != "https://checkout.stripe.test/c/cs_test_1" || user != "sk_test_abc" {
		t.Fatalf("session %+v, basic auth user %q", s, user)
	}
	for k, v := range map[string]string{
		"mode": "payment", "line_items[0][price_data][currency]": "usd", "line_items[0][price_data][unit_amount]": "1500",
		"line_items[0][price_data][product_data][name]": "Pro", "customer_email": "a@b.co",
		"client_reference_id": "u1", "metadata[user_id]": "u1", "success_url": "http://s", "cancel_url": "http://c",
	} {
		if got.Get(k) != v {
			t.Errorf("form %s = %q, want %q", k, got.Get(k), v)
		}
	}

	if _, err := c.CreateCheckoutSession(context.Background(), services.StripeCheckoutParams{
		Mode: "subscription", PriceID: "price_9", SuccessURL: "http://s", CancelURL: "http://c"}); err != nil {
		t.Fatal(err)
	}
	if got.Get("mode") != "subscription" || got.Get("line_items[0][price]") != "price_9" || got.Has("line_items[0][price_data][currency]") {
		t.Errorf("subscription form wrong: %v", got)
	}
}

func TestCheckoutSurfacesStripeErrors(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		w.WriteHeader(http.StatusBadRequest)
		_, _ = w.Write([]byte(`{"error":{"message":"No such price: 'price_x'"}}`))
	}))
	defer srv.Close()
	c := stripeClient(config.Config{StripeSecretKey: "sk_test_abc", StripeAPIBaseURL: srv.URL})
	_, err := c.CreateCheckoutSession(context.Background(), services.StripeCheckoutParams{PriceID: "price_x", SuccessURL: "http://s", CancelURL: "http://c"})
	if err == nil || !strings.Contains(err.Error(), "No such price") || errors.Is(err, services.ErrInvalidCheckout) {
		t.Fatalf("want the Stripe message as an upstream error, got %v", err)
	}
}
