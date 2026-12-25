from typing import List, Union
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # =========================================================================
    # 1. Application, DNS & Server Settings
    # =========================================================================
    PROJECT_NAME: str = "propOS Engine API"
    VERSION: str = "1.0.0"
    API_V1_STR: str = "/api/v1"
    APP_DOMAIN: str = "localhost"
    FRONTEND_URL: str = "http://localhost:3001"
    BACKEND_PUBLIC_URL: str = "http://127.0.0.1:8000"
    HOST: str = "0.0.0.0"
    PORT: int = 8000
    WEBSITES_PORT: int = 8000

    # =========================================================================
    # 2. Authentication & Security
    # =========================================================================
    SECRET_KEY: str = ""
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24 * 7  # 7 days
    ALGORITHM: str = "HS256"

    # =========================================================================
    # 3. Database & Supabase Configuration
    # =========================================================================
    DATABASE_URL: str = ""
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_ANON_KEY: str = ""

    # =========================================================================
    # 4. CORS & Networking
    # =========================================================================
    ALLOWED_ORIGINS: Union[str, List[str]] = "*"
    ALLOWED_ORIGIN_REGEX: str = r"https?://.*"

    # =========================================================================
    # 5. Transactional Email (Brevo & SMTP Fallback)
    # =========================================================================
    BREVO_API_KEY: str = ""
    BREVO_FROM_EMAIL: str = "noreply@propos.ai"
    BREVO_FROM_NAME: str = "PropOS"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_USE_TLS: bool = True
    ALLOW_DEV_OTP_FALLBACK: bool = True

    # =========================================================================
    # 6. Rate Limiting, Trial Lifecycle & Asset CDN
    # =========================================================================
    RATE_LIMIT_ENABLED: bool = True
    FREE_TRIAL_DAYS: int = 30
    TRIAL_EXPORT_GRACE_DAYS: int = 7
    CDN_BASE_URL: str = ""
    SUPABASE_CDN_BUCKET: str = ""

    # =========================================================================
    # 7. LLM, RAG & Voice AI Keys / Endpoints / Models
    # =========================================================================
    LLM_PROVIDER: str = "openrouter"
    OPENAI_API_KEY: str = ""
    OPENROUTER_API_KEY: str = ""
    OPENROUTER_TTS_API_KEY: str = ""
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    OPENROUTER_MODEL: str = "openai/gpt-4o-mini"
    OPENROUTER_TTS_MODEL: str = "fish-audio/s2.1-pro-free:free"
    OPENROUTER_TTS_VOICE: str = "flux-alexis-en"
    NVIDIA_API_KEY: str = ""
    NVIDIA_BASE_URL: str = "https://integrate.api.nvidia.com/v1"
    NVIDIA_MODEL: str = "nvidia/nemotron-3.5-lightning-30b-a3b"

    # =========================================================================
    # 8. Country-Aware Payments (Razorpay, UPI, Credit Cards, Stripe)
    # =========================================================================
    PAYMENT_MODE: str = "test"  # "test" or "live"
    RAZORPAY_ENABLED: bool = True
    RAZORPAY_KEY_ID: str = ""
    RAZORPAY_KEY_SECRET: str = ""
    RAZORPAY_WEBHOOK_SECRET: str = ""
    UPI_MERCHANT_VPA: str = "propos@icici"
    UPI_MERCHANT_NAME: str = "PropOS Platform"
    STRIPE_PUBLISHABLE_KEY: str = ""
    STRIPE_SECRET_KEY: str = ""

    @property
    def cors_origins(self) -> List[str]:
        default_origins = [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:3001",
            "http://127.0.0.1:3001",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
        ]
        if self.FRONTEND_URL and self.FRONTEND_URL.strip():
            default_origins.append(self.FRONTEND_URL.strip().rstrip("/"))
        if self.BACKEND_PUBLIC_URL and self.BACKEND_PUBLIC_URL.strip():
            default_origins.append(self.BACKEND_PUBLIC_URL.strip().rstrip("/"))
        if isinstance(self.ALLOWED_ORIGINS, str):
            parsed = [
                o.strip().rstrip("/")
                for o in self.ALLOWED_ORIGINS.split(",")
                if o.strip() and o.strip() != "*"
            ]
            return list(dict.fromkeys(default_origins + parsed))
        return list(dict.fromkeys(default_origins + list(self.ALLOWED_ORIGINS)))

    class Config:
        case_sensitive = True
        env_file = ".env"
        extra = "ignore"


settings = Settings()
