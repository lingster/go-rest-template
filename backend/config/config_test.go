package config_test

import (
	"strings"
	"testing"

	"github.com/lingster/go-rest-template/backend/config"
)

func prod() *config.Config {
	return &config.Config{AppEnv: "prod", DBDriver: "postgres", MailDriver: "smtp", SMTPRequireTLS: true,
		JWTSecret: strings.Repeat("s", 40), CookieSecure: true}
}

func TestProdRejectsWeakAdminPassword(t *testing.T) {
	for _, pw := range []string{config.DefaultAdminPassword, "short-pw"} {
		c := prod()
		c.AdminPassword = pw
		if err := c.Validate(); err == nil {
			t.Errorf("ADMIN_PASSWORD %q must be rejected in prod", pw)
		}
	}
	c := prod()
	c.AdminPassword = "a-long-unique-admin-password"
	if err := c.Validate(); err != nil {
		t.Errorf("strong password rejected: %v", err)
	}
	c.AdminPassword = ""
	if err := c.Validate(); err != nil {
		t.Errorf("no seeding must be fine: %v", err)
	}
}

func TestSwaggerEnabledDefaultsByEnvironment(t *testing.T) {
	cases := []struct {
		env, override string
		want          bool
	}{
		{"dev", "", true}, {"test", "", true}, {"prod", "", false},
		{"prod", "true", true}, {"dev", "false", false},
		{"prod", "not-a-bool", false}, // unparsable values fall back to the environment default
	}
	for _, c := range cases {
		t.Setenv("APP_ENV", c.env)
		t.Setenv("SWAGGER_ENABLED", c.override)
		if c.env == "prod" {
			t.Setenv("JWT_SECRET", strings.Repeat("s", 40))
		}
		cfg, err := config.Load()
		if err != nil {
			t.Fatalf("%+v: %v", c, err)
		}
		if cfg.SwaggerEnabled != c.want {
			t.Errorf("APP_ENV=%s SWAGGER_ENABLED=%q: got %v, want %v", c.env, c.override, cfg.SwaggerEnabled, c.want)
		}
	}
}

func TestProdWarnsWhenSwaggerEnabled(t *testing.T) {
	c := prod()
	if w := c.Warnings(); len(w) != 0 {
		t.Fatalf("swagger off must not warn: %v", w)
	}
	c.SwaggerEnabled = true
	w := c.Warnings()
	if len(w) != 1 || !strings.Contains(w[0], "SWAGGER_ENABLED") {
		t.Fatalf("expected a swagger warning, got %v", w)
	}
	c.AppEnv = "dev"
	if w := c.Warnings(); len(w) != 0 {
		t.Fatalf("dev must not warn: %v", w)
	}
}

func TestProdRejectsWildcardCORS(t *testing.T) {
	c := prod()
	c.CORSAllowedOrigins = []string{"https://app.example.com", "*"}
	if err := c.Validate(); err == nil {
		t.Error("CORS_ALLOWED_ORIGINS=* must be rejected in prod")
	}
	c.CORSAllowedOrigins = []string{"https://app.example.com"}
	if err := c.Validate(); err != nil {
		t.Errorf("explicit origins rejected: %v", err)
	}
	c.AppEnv = "dev"
	c.CORSAllowedOrigins = []string{"*"}
	if err := c.Validate(); err != nil {
		t.Errorf("dev may use *: %v", err)
	}
}

func TestProdWarnings(t *testing.T) {
	c := prod()
	if w := c.Warnings(); len(w) != 0 {
		t.Fatalf("safe prod config must not warn: %v", w)
	}
	c.MailDriver = "console"
	c.CookieSecure = false
	c.WebAuthnRPOrigins = []string{"http://app.example.com"}
	if w := c.Warnings(); len(w) != 3 {
		t.Fatalf("expected 3 warnings, got %v", w)
	}
	c.AppEnv = "dev"
	if w := c.Warnings(); len(w) != 0 {
		t.Fatalf("dev must not warn: %v", w)
	}
}

func TestStripeMockModeDefaultsByEnvironment(t *testing.T) {
	cases := []struct {
		env, key string
		want     bool
	}{{"dev", "", true}, {"dev", "sk_test_x", false}, {"prod", "", false}}
	for _, tc := range cases {
		t.Setenv("APP_ENV", tc.env)
		t.Setenv("STRIPE_SECRET_KEY", tc.key)
		t.Setenv("JWT_SECRET", strings.Repeat("s", 40))
		t.Setenv("DB_DRIVER", "sqlite")
		t.Setenv("CORS_ALLOWED_ORIGINS", "https://app.example.com")
		c, err := config.Load()
		if err != nil {
			t.Fatalf("%+v: %v", tc, err)
		}
		if c.StripeMockMode != tc.want {
			t.Errorf("%s key=%q: StripeMockMode=%v, want %v", tc.env, tc.key, c.StripeMockMode, tc.want)
		}
	}
}

func TestBillingEnabledOnlyWithKeyOrMock(t *testing.T) {
	if (&config.Config{}).BillingEnabled() {
		t.Error("unconfigured billing must be disabled")
	}
	if !(&config.Config{StripeSecretKey: "sk_test_x"}).BillingEnabled() || !(&config.Config{StripeMockMode: true}).BillingEnabled() {
		t.Error("a key or mock mode must enable billing")
	}
}

func TestProdRejectsStripeMockMode(t *testing.T) {
	c := prod()
	c.StripeMockMode = true
	if err := c.Validate(); err == nil {
		t.Fatal("STRIPE_MOCK_MODE=true must be refused in prod")
	}
}
