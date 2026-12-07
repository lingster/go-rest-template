// Package container is the composition root: it wires repositories and services, and exposes them
// to Beego controllers/filters (which are instantiated by the framework and cannot take constructor args).
package container

import (
	"sync/atomic"

	"github.com/lingster/go-rest-template/backend/config"
	"github.com/lingster/go-rest-template/backend/mail"
	"github.com/lingster/go-rest-template/backend/repositories"
	"github.com/lingster/go-rest-template/backend/services"
)

// Container holds the wired application services.
type Container struct {
	Cfg      *config.Config
	Repos    *repositories.Set
	Audit    *services.AuditService
	Tokens   *services.TokenService
	Users    *services.UserService
	MFA      *services.MFAService
	Passkeys *services.PasskeyService
	Auth     *services.AuthService
	Admin    *services.AdminService
	Billing  *services.BillingService
	Mailer   mail.Mailer
}

// Option customises container wiring (tests inject fakes).
type Option func(*options)

type options struct{ google services.GoogleTokenVerifier }

// WithGoogleVerifier replaces the Google ID token verifier (used even when GOOGLE_CLIENT_IDS is empty).
func WithGoogleVerifier(v services.GoogleTokenVerifier) Option {
	return func(o *options) { o.google = v }
}

// Async mail delivery: a few workers are plenty for transactional mail; the queue absorbs bursts.
const (
	mailWorkers   = 4
	mailQueueSize = 1000
)

// NewMailer builds the configured mail driver, delivering asynchronously (see mail.AsyncMailer).
func NewMailer(cfg *config.Config) mail.Mailer {
	var m mail.Mailer = mail.ConsoleMailer{}
	if cfg.MailDriver == "smtp" {
		m = &mail.SMTPMailer{Host: cfg.SMTPHost, Port: cfg.SMTPPort, Username: cfg.SMTPUsername,
			Password: cfg.SMTPPassword, From: cfg.MailFrom, RequireTLS: cfg.SMTPRequireTLS}
	}
	return mail.NewAsync(m, mailWorkers, mailQueueSize)
}

// New wires everything. mailer may be nil (the configured driver is used).
func New(cfg *config.Config, repos *repositories.Set, mailer mail.Mailer, opts ...Option) (*Container, error) {
	var o options
	for _, opt := range opts {
		opt(&o)
	}
	if o.google == nil && cfg.GoogleEnabled() {
		o.google = services.NewJWKSGoogleVerifier(cfg.GoogleClientIDs, "", nil)
	}
	if mailer == nil {
		mailer = NewMailer(cfg)
	}
	box, err := services.NewSecretBox(cfg.JWTSecret)
	if err != nil {
		return nil, err
	}
	hasher := services.BcryptHasher{Cost: cfg.BcryptCost}
	audit := services.NewAuditService(repos.Audit)
	tokens := services.NewTokenService(cfg.JWTSecret, cfg.AccessTokenTTL, cfg.RefreshTokenTTL, repos.RefreshTokens, repos.Users, audit)
	users := services.NewUserService(repos.Users, repos.Passkeys, repos.Identities, audit)
	ott := services.NewOneTimeTokenService(repos.OneTime)
	mfa := services.NewMFAService(repos.Users, repos.Recovery, hasher, box, audit, cfg.WebAuthnRPName, services.NewFactorLimiter())
	passkeys, err := services.NewPasskeyService(cfg, repos.Passkeys, repos.Users, services.NewMemorySessionStore(), audit)
	if err != nil {
		return nil, err
	}
	auth := services.NewAuthService(cfg, repos, o.google, hasher, tokens, ott, mfa, passkeys, users, mailer, audit,
		services.NewMailLimiter())
	auth.LoginThrottle = services.NewLoginThrottle()
	admin := services.NewAdminService(repos, hasher, tokens, users, audit)
	billing := services.NewBillingService(cfg, services.NewStripeClient(cfg), audit)
	return &Container{Cfg: cfg, Repos: repos, Audit: audit, Tokens: tokens, Users: users, MFA: mfa,
		Passkeys: passkeys, Auth: auth, Admin: admin, Billing: billing, Mailer: mailer}, nil
}

// Version is the build version reported by /healthz (set from main.version).
var Version = "dev"

var current atomic.Pointer[Container]

// Set installs the process-wide container.
func Set(c *Container) { current.Store(c) }

// Get returns the process-wide container (nil before Set).
func Get() *Container { return current.Load() }
