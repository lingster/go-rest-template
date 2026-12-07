package controllers

import (
	"io"

	"github.com/lingster/go-rest-template/backend/apperr"
	"github.com/lingster/go-rest-template/backend/dto"
)

// BillingController serves the billing endpoints: the public configuration and the authenticated
// checkout (a single namespace so bee generates one swagger tag; auth is applied per action).
type BillingController struct{ BaseController }

// Config reports whether billing is enabled
// @Title BillingConfig
// @Description Public configuration so clients know whether to show a "Buy" button. The publishable key is not a secret. enabled=false until STRIPE_SECRET_KEY is set (or STRIPE_MOCK_MODE is on in dev).
// @Success 200 {object} dto.BillingConfigResponse
// @router /config [get]
func (c *BillingController) Config() { c.OK(c.C.Billing.Config()) }

// Checkout opens a Stripe Checkout session
// @Title CreateCheckout
// @Description Creates a hosted Checkout session for the configured price (STRIPE_PRICE_ID, or STRIPE_AMOUNT/STRIPE_CURRENCY for one-off payments) and returns its URL. The client never chooses the amount. In mock mode the URL is the success page.
// @Security BearerAuth
// @Param	body	body	dto.CheckoutRequest	false	"Checkout mode (default payment)"
// @Success 200 {object} dto.CheckoutResponse
// @Failure 422 validation_error
// @Failure 401 unauthorized
// @Failure 503 billing_disabled
// @router /checkout [post]
func (c *BillingController) Checkout() {
	if !c.RequireAuth() {
		return
	}
	var req dto.CheckoutRequest
	if !c.DecodeOptional(&req) {
		return
	}
	res, err := c.C.Billing.Checkout(c.ReqContext(), c.CurrentUser(), &req)
	if err != nil {
		c.Fail(err)
		return
	}
	c.OK(res)
}

// WebhookController receives Stripe webhook events.
type WebhookController struct{ BaseController }

// Stripe receives verified Stripe events
// @Title StripeWebhook
// @Description Verifies the Stripe-Signature header (HMAC-SHA256, 5 minute tolerance) against the raw body. Unknown event types are acknowledged with 200 so Stripe does not retry them; a bad signature is 401, billing not configured is 503 and handler failures are 5xx (Stripe retries).
// @Success 200 {object} dto.Message
// @Failure 401 unauthorized
// @Failure 503 billing_disabled
// @router /stripe [post]
func (c *WebhookController) Stripe() {
	body, err := io.ReadAll(io.LimitReader(c.Ctx.Request.Body, maxBodyBytes))
	if err != nil {
		c.Fail(apperr.Validation(map[string]string{"body": "unreadable payload"}))
		return
	}
	if err := c.C.Billing.HandleWebhook(c.ReqContext(), body, c.Ctx.Input.Header("Stripe-Signature")); err != nil {
		c.Fail(err)
		return
	}
	c.Message(200, "received")
}
