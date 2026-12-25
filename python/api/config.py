"""Application configuration loaded from environment variables.

All family-assistant-specific env vars are prefixed with FA_. The values are
validated by pydantic-settings and exposed via ``get_settings()`` as a cached
singleton so every subsystem (API, Alembic migrations, CLI tools) reads the
exact same values.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    FA_DB_HOST: str = "localhost"
    FA_DB_PORT: int = 5432
    FA_DB_USER: str = "family_assistant"
    FA_DB_PWD: str = ""
    FA_DB_NAME: str = "family_assistant"

    FA_ENCRYPTION_KEY: str = Field(
        default="",
        description=(
            "url-safe base64 32-byte Fernet key used to encrypt sensitive "
            "columns (SSNs, account numbers, VINs, etc.)."
        ),
    )

    FA_STORAGE_ROOT: str = "./resources/family"
    FA_CORS_ORIGINS: str = "http://localhost:5173"

    # ---- Authentication / authorization --------------------------------
    # Comma-separated list of email addresses with full admin access to
    # the app (every CRUD page, every family). Anything NOT in this list
    # falls through to ``people.email_address`` matching: a Google login
    # whose verified email matches a Person row gets the "member" role
    # scoped to that person's family. An email matching neither gets
    # rejected at the OAuth callback with no cookie set.
    ADMIN_EMAILS: str = ""

    # Browser-login Google OAuth client. Distinct from the existing
    # GOOGLE_OAUTH_CLIENT_ID/SECRET above (which are Avi's Gmail +
    # Calendar grant) so the user-login flow can request only the
    # non-sensitive openid+email+profile scopes — no Gmail send, no
    # Calendar write — and so revoking one credential set doesn't
    # disconnect Avi's mailbox by accident. Create a second
    # "Web application" OAuth client in Google Cloud Console with
    # redirect URI USER_LOGIN_GOOGLE_REDIRECT_URI.
    USER_LOGIN_GOOGLE_CLIENT_ID: Optional[str] = None
    USER_LOGIN_GOOGLE_CLIENT_SECRET: Optional[str] = None
    USER_LOGIN_GOOGLE_REDIRECT_URI: str = (
        "http://localhost:8000/api/auth/google/callback"
    )

    # 32-byte (or longer) random secret used to HMAC-sign the session
    # cookie payload. Generate with::
    #
    #     python -c "import secrets; print(secrets.token_urlsafe(48))"
    #
    # If you rotate this everyone is logged out (existing cookies fail
    # signature verification). Empty = the auth module hard-fails on
    # first sign attempt, so set this before booting with auth in
    # front of the app.
    SESSION_SECRET_KEY: str = ""
    # Cookie name used for the signed session payload. Mostly cosmetic
    # — change only if it collides with another app on the same host.
    SESSION_COOKIE_NAME: str = "fa_session"
    # How long a cookie stays valid before the user is forced back
    # through the Google consent screen. Sliding refresh: every
    # authenticated request mints a fresh cookie with a new exp, so
    # an actively-using member effectively never gets logged out.
    SESSION_LIFETIME_DAYS: int = 30
    # Public origin the app is reachable from (used to flip the
    # ``Secure`` cookie attribute on automatically when serving over
    # HTTPS via ngrok). Leave at the localhost default for pure
    # local-dev. The OAuth redirect URI itself is configured
    # separately via USER_LOGIN_GOOGLE_REDIRECT_URI so it matches
    # what's registered with Google exactly.
    PUBLIC_BASE_URL: str = "http://localhost:8000"

    # Third-party model providers. These are unprefixed because they are
    # shared with other experiments in the same repo.
    GEMINI_API_KEY: Optional[str] = None
    GEMINI_PROJECT_ID: Optional[str] = None

    # ---- LLM provider chain (api.ai.llm) ------------------------------
    # Ordered, comma-separated. Every LLM call tries the first provider
    # and falls through to the next on failure, so ``ollama`` last means
    # Avi keeps answering on local models when the internet is down.
    # Providers without credentials are skipped. Gemini is not a value
    # here — it is only used for web search via FA_SEARCH_PROVIDER.
    AI_LLM_PROVIDERS: str = "grok,claude,ollama"
    # After a provider is unreachable / rejects its key / is overloaded,
    # skip it for this many seconds before probing it again.
    AI_LLM_FAILOVER_COOLDOWN_S: float = 60.0

    # xAI Grok. ``GROK_API_KEY`` is the preferred name; ``XAI_API_KEY``
    # is accepted as an alias so a key minted in the xAI console works
    # without renaming.
    GROK_API_KEY: Optional[str] = None
    XAI_API_KEY: Optional[str] = None
    GROK_API_BASE: str = "https://api.x.ai/v1"
    # Heavy tier: agent loop, streaming chat, greetings.
    GROK_MODEL: str = "grok-4.6"
    # Fast tier: one-token classifiers, family recall, the SQL planner,
    # the action micro-loop, acks.
    GROK_FAST_MODEL: str = "grok-4.3"

    # Anthropic Claude. Skipped while the key is unset or a placeholder.
    ANTHROPIC_API_KEY: Optional[str] = None
    CLAUDE_API_BASE: str = "https://api.anthropic.com/v1"
    CLAUDE_MODEL: str = "claude-sonnet-5-5"
    CLAUDE_FAST_MODEL: str = "claude-haiku-5-5"
    # output_config.effort for agent turns: low | medium | high.
    CLAUDE_EFFORT: str = "medium"

    # ---- Google OAuth (Gmail + Calendar for the assistant) -------------
    # Created in Google Cloud Console under
    #   APIs & Services → Credentials → Create OAuth client ID
    #     Application type: Web application
    #     Authorized redirect URI: <GOOGLE_OAUTH_REDIRECT_URI>
    # The redirect URI must match exactly. ``http://localhost`` is allowed
    # by Google specifically for desktop/local-dev workflows; no public
    # domain is required.
    GOOGLE_OAUTH_CLIENT_ID: Optional[str] = None
    GOOGLE_OAUTH_CLIENT_SECRET: Optional[str] = None
    GOOGLE_OAUTH_REDIRECT_URI: str = (
        "http://localhost:8000/api/admin/google/oauth/callback"
    )
    # After the callback succeeds, where to send the user's browser back
    # to in the React admin app. Leave at the default for ``npm run dev``;
    # adjust if you serve the UI from a different origin.
    GOOGLE_OAUTH_POST_LOGIN_REDIRECT: str = "http://localhost:5173/admin"

    # ---- Contacts (each family member's own address book) --------------
    # Which provider "add them to my contacts" uses when a person hasn't
    # picked one. 'google' is the only working provider today; 'apple'
    # is a placeholder adapter.
    CONTACTS_DEFAULT_PROVIDER: str = "google"
    # Redirect URI for the per-person Google Contacts consent flow. Uses
    # the same OAuth client as GOOGLE_OAUTH_CLIENT_ID, so this exact URI
    # must be added to that client's Authorized redirect URIs. Leave
    # unset to use <PUBLIC_BASE_URL>/api/contacts/google/oauth/callback.
    GOOGLE_CONTACTS_OAUTH_REDIRECT_URI: Optional[str] = None

    # ---- Local models (Ollama, the offline fallback) -------------------
    # Base URL for the local Ollama daemon.
    AI_OLLAMA_HOST: str = "http://localhost:11434"
    # Heavy tier offline: Google Gemma 4 31B (dense, 256K context).
    AI_OLLAMA_MODEL: str = "gemma4:31b"
    # Tried when the heavy model is missing or errors: Meta Muse
    # Glimmer 30B, tuned for tool use. Empty disables the backup.
    AI_OLLAMA_BACKUP_MODEL: str = "muse-glimmer"
    # Fast tier offline (classifiers, acks, planner). Falls back to the
    # heavy model when it isn't pulled.
    AI_OLLAMA_FAST_MODEL: str = "gemma4:e2b"
    # Optional local model for AI-owned monitoring runs, which can
    # spend 30+ s reasoning over web-search results. Only used when the
    # run lands on Ollama; empty means the heavy tier.
    AI_OLLAMA_THINKING_MODEL: str = ""
    # When true the monitoring agent loop sends ``"think": true`` on
    # /api/chat so Ollama runs the model's extended-reasoning path
    # (Gemma 4 supports this) — slower but markedly better on
    # multi-source research. No effect for models that don't expose
    # the flag; Ollama silently ignores unknown options.
    AI_OLLAMA_THINKING_ENABLED: bool = True

    # ---- Tiered messaging: fast acknowledgement before heavy reply -----
    # Push-style surfaces (Telegram, SMS) leave the user staring at a
    # silent chat for the 5-30 s the heavyweight agent needs to respond.
    # When this flag is on, every inbound that's likely to take a while
    # gets a quick "I'm looking into that..." ack from the lightweight
    # model first, then the full answer arrives as a follow-up message
    # once the agent loop converges. Set false to revert to the original
    # single-reply behaviour.
    AI_FAST_ACK_ENABLED: bool = True
    # Race window. We start the heavy agent immediately and only fire
    # the fast-model ack if the agent hasn't finished within this many
    # seconds. Tune to taste: shorter = more acks (chattier UX), longer
    # = fewer acks (sometimes silent for several seconds).
    AI_FAST_ACK_AFTER_SECONDS: float = 3.0
    # Hard ceiling on how long the fast model itself may run before we
    # give up on the ack and stay silent. ``gemma4:e2b`` warm runs in
    # ~300–700 ms on Apple Silicon, but a cold load (first request
    # of the day, or after Ollama unloads it) can take 3–4 s before
    # the first token. Six seconds gives the cold path enough room
    # without letting a truly stuck call drag the user-visible
    # latency past the heavy reply itself. The lifespan warmup
    # (`api.ai.ollama.warmup_model`) plus `keep_alive=1h` on every
    # ack call keep the model warm so this cap rarely matters.
    AI_FAST_ACK_TIMEOUT_SECONDS: float = 6.0
    # Interval (seconds) between background warmup pings that re-pin
    # both the heavy and fast Ollama models in memory. Ollama's
    # ``keep_alive=1h`` is reset on every call, so as long as we
    # ping before the hour is up the models never unload during
    # idle stretches. Defaults to 50 min (3000 s) — comfortably
    # under the 1 h pin so a missed ping or a slow start still
    # leaves headroom. Lower this in dev to stress-test the
    # keep-alive path; raising it past 3600 risks cold loads.
    AI_MODEL_KEEPALIVE_INTERVAL_S: float = 3000.0
    # Bound on concurrent heavy-agent runs across all messaging
    # surfaces. Ollama serialises GPU access anyway, so making this
    # large mostly wastes RAM — but a small pool lets a Telegram
    # ack fire even while a long-running SMS agent is still mid-flight.
    AI_BACKGROUND_AGENT_MAX_WORKERS: int = 4
    # Cosine-similarity threshold for a face recognition match. Higher =
    # stricter. 0.40–0.45 is a good default for InsightFace buffalo_l
    # embeddings (ArcFace, 512-dim).
    AI_FACE_MATCH_THRESHOLD: float = 0.40
    # Apple-Silicon / Mac Studio optimization. When true we initialize
    # InsightFace with the CoreML execution provider so face detection +
    # embedding runs on the GPU / ANE instead of CPU. Set to false on a
    # plain Linux box; the code auto-falls-back to CPU if CoreML isn't
    # actually available.
    AI_MAC_STUDIO_OPTIMIZED: bool = True
    # Where InsightFace stores downloaded model packs (~300 MB on first run).
    AI_INSIGHTFACE_HOME: Optional[str] = None

    # ---- Text-to-speech (voice adapters) -------------------------------
    # Master switch for TTS. When false the ``/tts`` endpoint still
    # responds but returns 503, and the UI falls back to silent text.
    AI_TTS_ENABLED: bool = True
    # Primary voice adapter: "elevenlabs" (cloud) or "kokoro" (local).
    AI_VOICE_ADAPTER: str = Field(
        default="elevenlabs",
        validation_alias=AliasChoices("AI_VOICE_ADAPTER", "AI_TTS_ENGINE"),
    )
    # Adapter used when the primary one errors at request time. Empty
    # string disables fallback.
    AI_VOICE_FALLBACK_ADAPTER: str = "kokoro"
    # Playback speed multiplier. 1.0 = natural, 1.1 feels a touch snappier.
    # ElevenLabs clamps this to 0.7–1.2.
    AI_TTS_SPEED: float = 1.0

    # Kokoro voice pack (af_bella, af_nicole, am_adam, bm_lewis, …). The
    # assistant's ``gender`` picks a gendered default when "auto".
    AI_KOKORO_VOICE: str = Field(
        default="auto",
        validation_alias=AliasChoices("AI_KOKORO_VOICE", "AI_TTS_VOICE"),
    )
    # Where Kokoro ONNX weights + voice pack live. Lazy-downloaded on
    # first use. Relative paths are resolved against the project root.
    AI_TTS_MODEL_DIR: str = "./resources/models/kokoro"

    ELEVENLABS_API_KEY: str = Field(
        default="",
        validation_alias=AliasChoices("ELEVENLABS_API_KEY", "ELEVANLABS_API_KEY"),
    )
    # A premade voice name (sarah, george, laura, …) or any voice id from
    # https://elevenlabs.io/app/voice-library. "auto" picks by gender.
    AI_ELEVENLABS_VOICE: str = "auto"
    # eleven_flash_v2_5 is the lowest-latency model; eleven_multilingual_v2
    # sounds richer but is slower.
    AI_ELEVENLABS_MODEL: str = "eleven_flash_v2_5"
    AI_ELEVENLABS_STABILITY: float = 0.5
    AI_ELEVENLABS_SIMILARITY: float = 0.75
    AI_ELEVENLABS_STYLE: float = 0.0
    AI_ELEVENLABS_SPEAKER_BOOST: bool = True
    AI_ELEVENLABS_TIMEOUT_S: float = 15.0

    # Minutes of inactivity after which a live AI-assistant session is
    # automatically closed with end_reason="timeout". Activity = new
    # participant, new message, or an explicit ensure-active ping from
    # the live page. Override via env when testing: AI_LIVE_SESSION_IDLE_MINUTES=2
    AI_LIVE_SESSION_IDLE_MINUTES: int = 30
    # Same idea for text-message threads (SMS / WhatsApp / Telegram):
    # after this long without a message the conversation ends and the
    # next text starts a fresh session (and fresh agent history).
    # Email sessions follow the Gmail thread instead and never idle out.
    AI_THREAD_SESSION_IDLE_MINUTES: int = 360
    # How much of the current session's transcript every surface hands
    # the agent as conversation history.
    AI_SESSION_HISTORY_MAX_MESSAGES: int = 20
    AI_SESSION_HISTORY_MAX_CHARS: int = 12_000

    # Seconds-window the /greet endpoint uses to decide whether the
    # speaker is "already mid-conversation" with Avi. If the most recent
    # chat-kind transcript message in the same live session is OLDER
    # than this many seconds, a fresh face-rec event re-greets the
    # person normally; if it's NEWER, the greeting is suppressed (a
    # sudden "Hi Ben!" mid-typing is jarring). Set to 0 to fully
    # disable the recent-activity suppression — every fresh face-rec
    # event greets, modulo the per-participant ``greeted_already``
    # flag.
    #
    # Background: when this was a boolean "any chat history at all"
    # check, a single chat exchange would silently kill all face-rec
    # greetings for the entire 30-minute idle window of the session.
    # The recent-window approach matches the intent ("don't interrupt
    # the user") without permanently muting greetings.
    AI_GREET_SUPPRESS_RECENT_CHAT_SECONDS: int = 120

    # Dynamic-SQL planner. When true the chat endpoint makes a quick
    # non-streaming LLM call before each message asking which SELECT
    # queries (if any) to run for additional context. With a 26B model
    # this adds 5-10 s of latency per turn, which is rarely worth it
    # because the static RAG block already dumps every household entity
    # (people, vehicles, pets, residences, insurance, accounts) into
    # the system prompt. Leave OFF unless you're experimenting with
    # tool-use prompts. The /api/aiassistant/sql endpoint and the
    # underlying sandboxed sql_tool are always available either way.
    AI_RAG_PLANNER_ENABLED: bool = False

    # ---- Email inbox poller --------------------------------------------
    # When ON, a background coroutine polls every connected assistant's
    # Gmail inbox for unread messages from REGISTERED family members and
    # replies via the agent loop. Set OFF to disable Avi's email
    # autopilot entirely (the OAuth connection itself remains intact).
    AI_EMAIL_INBOX_ENABLED: bool = True
    # Polling cadence in seconds. Email is treated as a low-urgency
    # async surface (people don't expect sub-minute replies), so we
    # default to 30 minutes to keep Gmail API quota usage minimal and
    # avoid noisy "tick" log lines. Drop to 60-120 s temporarily when
    # actively testing inbound flows; bump higher (e.g. 3600) to
    # effectively pause the surface without losing the OAuth grant.
    AI_EMAIL_INBOX_POLL_SECONDS: int = 30 * 60
    # Max unread messages fetched per poll cycle. Keeps a backlog from
    # spawning dozens of agent runs at once if a flood arrives.
    AI_EMAIL_INBOX_MAX_PER_TICK: int = 5

    # ---- Downtime recovery --------------------------------------------
    # One shared catch-up pass for mail and messages that arrived while
    # Avi was down. The FastAPI lifespan runs it before the live
    # pollers start, and ``scripts/recover_inbound.py`` runs the same
    # function on demand. The regular poller still drips through
    # anything left past these caps.
    AI_INBOUND_RECOVERY_ENABLED: bool = True
    # Unread Gmail messages examined per assistant per recovery pass.
    # Unknown senders are marked read quickly; only registered family
    # members spend an agent run.
    AI_INBOUND_RECOVERY_MAX_EMAILS: int = 100
    # SMS / WhatsApp / Telegram / Slack messages replayed per recovery pass.
    AI_INBOUND_RECOVERY_MAX_MESSAGES: int = 50
    # How far back to ask Twilio (SMS / WhatsApp) and Slack for inbound
    # messages that never reached the webhook. Already-audited messages
    # are skipped.
    AI_INBOUND_RECOVERY_SMS_LOOKBACK_HOURS: int = 72

    # ---- SMS inbox (Twilio) --------------------------------------------
    # Master switch for the inbound SMS webhook. When OFF the
    # ``/api/sms/twilio/inbound`` endpoint still exists but returns an
    # empty TwiML response without invoking the agent loop — useful for
    # silencing replies while debugging without disconnecting the number
    # at Twilio.
    AI_SMS_INBOUND_ENABLED: bool = True
    # Twilio account / auth credentials. The auth token signs every
    # webhook so we can verify the request really came from Twilio
    # (rather than someone hitting the endpoint with a forged form
    # post). When the token is empty we *log a warning and accept the
    # request anyway* — that mode is for local-dev only; in production
    # you must set TWILIO_AUTH_TOKEN.
    TWILIO_ACCOUNT_SID: Optional[str] = None
    TWILIO_AUTH_TOKEN: Optional[str] = None
    # The Twilio phone number Avi sends from. Replies will use this
    # number even if the inbound came in on a different "To" line, so
    # only set TWILIO_PRIMARY_PHONE to a number you actually own.
    TWILIO_PRIMARY_PHONE: Optional[str] = None
    # Messaging Service that owns TWILIO_PRIMARY_PHONE and the A2P
    # 10DLC campaign. US carriers reject outbound 10DLC SMS that is
    # sent with a bare ``From`` (Twilio error 30034) — replies must go
    # through this MG… SID once the campaign is approved.
    TWILIO_MESSAGING_SERVICE_SID: Optional[str] = None
    # Public URL Twilio uses to reach our webhook, e.g.
    # https://your-tunnel.ngrok.app/api/sms/twilio/inbound — must match
    # exactly because it is part of the X-Twilio-Signature input. Leave
    # unset to derive it from the incoming request URL (works in most
    # cases but breaks if there is a load balancer between Twilio and
    # us that rewrites the host header).
    TWILIO_WEBHOOK_PUBLIC_URL: Optional[str] = None

    def twilio_status_callback_url(self) -> Optional[str]:
        """Derive the outbound-SMS status callback from the inbound webhook URL.

        Twilio POSTs delivery receipts (``delivered`` / ``undelivered`` +
        ``ErrorCode``) here. We swap the inbound path's trailing
        ``/inbound`` for ``/status`` so operators only have to pin one
        public URL.
        """
        inbound = (self.TWILIO_WEBHOOK_PUBLIC_URL or "").rstrip("/")
        suffix = "/inbound"
        if inbound.endswith(suffix):
            return inbound[: -len(suffix)] + "/status"
        return None
    # Hard cap on per-message body length when we send a reply. SMS
    # itself supports up to 1600 chars (= 10 segments) but most users
    # appreciate brevity over a wall of text — pick a number you'd be
    # OK reading on a phone screen.
    AI_SMS_REPLY_MAX_CHARS: int = 480

    # ---- WhatsApp inbox (Twilio) ---------------------------------------
    # Master switch for the inbound-WhatsApp branch of the Twilio
    # webhook. Off by default — flip to true once
    # TWILIO_WHATSAPP_SENDER_NUMBER is set and the WhatsApp business
    # sender is approved on the Twilio side. When OFF the webhook still
    # logs the inbound (status='failed', status_reason explains the
    # disable) but never invokes the agent loop or sends a reply.
    AI_WHATSAPP_INBOUND_ENABLED: bool = False
    # The WhatsApp Business sender (E.164, e.g. ``+14155238886`` for the
    # Twilio sandbox) Avi sends from. Twilio expects the API to receive
    # this with a ``whatsapp:`` prefix; we add the prefix in
    # ``integrations.twilio_sms.send_whatsapp`` so this value should be
    # the bare E.164 number without the prefix. When unset the webhook
    # records the inbound row but cannot reply.
    TWILIO_WHATSAPP_SENDER_NUMBER: Optional[str] = None
    # WhatsApp permits much longer message bodies than SMS (Twilio caps
    # at 4096 chars for free-form replies). 1024 still keeps replies
    # phone-screen-readable while giving the agent room for richer
    # answers since WhatsApp readers expect chat-style longer messages
    # vs. SMS terseness.
    AI_WHATSAPP_REPLY_MAX_CHARS: int = 1024
    # Resend an undelivered WhatsApp reply by SMS (TWILIO_PRIMARY_PHONE)
    # before trying Telegram / email. SMS only lands once the A2P 10DLC
    # campaign is approved; until then carriers block it (30034) and the
    # failure receipt moves the reply on to Telegram / email.
    AI_WHATSAPP_SMS_FALLBACK_ENABLED: bool = True

    # ---- Telegram inbox ------------------------------------------------
    # Master switch for the Telegram long-poll loop. When OFF the bot
    # poller never starts and inbound messages pile up on Telegram's
    # side until the loop is re-enabled (Telegram retains undelivered
    # updates for ~24 h).
    AI_TELEGRAM_INBOUND_ENABLED: bool = True
    # Bot token from BotFather (e.g. ``123456:ABCdef...``). When unset
    # the poller logs once at startup and stays idle — Telegram is the
    # only surface that hard-requires a credential to do anything at
    # all, so we degrade gracefully rather than crash.
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    # Long-poll timeout passed to getUpdates. Telegram holds the
    # request open for up to this many seconds when there's nothing
    # new, which is the cheapest way to get near-instant delivery
    # without webhooks or polling-storms.
    AI_TELEGRAM_LONGPOLL_SECONDS: int = 25
    # Hard cap on updates fetched per getUpdates call. Each one runs
    # the full agent pipeline so a flood from one chatty user can't
    # spawn dozens of LLM runs in parallel.
    AI_TELEGRAM_INBOX_MAX_PER_TICK: int = 10
    # Soft cap on outbound message length. Telegram allows 4096; we
    # keep replies friendlier-sized by default but bump higher than
    # SMS because Telegram has no carrier-segmenting cost.
    AI_TELEGRAM_REPLY_MAX_CHARS: int = 3500

    # When the inbox sees a sender it doesn't recognise, optionally
    # reply with a one-tap "Share my phone number" button so Avi can
    # auto-bind that Telegram identity to a Person row whose
    # mobile/home/work phone matches. Disable to fall back to the
    # original silent-drop behaviour (only out-of-band invites can
    # link a sender). Telegram never exposes a sender's phone or
    # email through any other Bot API surface — explicit consent via
    # this prompt is the only path.
    AI_TELEGRAM_AUTO_LINK_BY_PHONE: bool = True
    # Don't re-prompt the same chat for a contact share more than
    # once inside this window. Prevents Avi from spamming a button
    # at every "what?" message a stranger sends.
    AI_TELEGRAM_CONTACT_PROMPT_COOLDOWN_HOURS: int = 24

    # Two-factor verification of a Telegram contact share via Twilio
    # SMS. The phone number inside `message.contact` is supplied by
    # the user's client and a custom MTProto client could forge it,
    # so we don't trust the contact share alone. Instead we text a
    # one-time code to the matched Person.mobile_phone_number and
    # require the user to echo it back into Telegram before binding
    # `Person.telegram_user_id`.
    #
    # TTL is the wall-clock deadline for replying with the code;
    # 10 min covers "switch apps, copy the code, switch back" without
    # leaving stale challenges around for hours. Max attempts gives
    # the user room for typos but caps brute-force at a 5e-6 success
    # rate against a 6-digit keyspace. Code length matches the
    # universal SMS-2FA convention.
    AI_TELEGRAM_VERIFY_TTL_MINUTES: int = 10
    AI_TELEGRAM_VERIFY_MAX_ATTEMPTS: int = 5
    AI_TELEGRAM_VERIFY_CODE_LENGTH: int = 6

    # ---- Slack inbox (Events API webhook) ------------------------------
    # Master switch. When OFF the webhook still verifies and records each
    # message from a family member but never runs the agent or replies.
    AI_SLACK_INBOUND_ENABLED: bool = True
    # Signs every Events API request (Basic Information → App Credentials
    # → Signing Secret). Without it the webhook refuses every request.
    SLACK_APP_SIGNING_SECRET: Optional[str] = None
    # When set, events for any other Slack app are dropped.
    SLACK_APP_ID: Optional[str] = None
    # Avi's two Slack identities. The bot token (xoxb-) is the app's own
    # bot user: people DM the app. The user token (xoxp-) belongs to
    # Avi's regular Slack account: people DM Avi like any other member.
    # Either is enough; a reply always goes out from the identity that
    # received the message.
    SLACK_BOT_TOKEN: Optional[str] = None
    SLACK_USER_TOKEN: Optional[str] = None
    # Slack accepts far longer messages; this keeps replies chat-sized.
    AI_SLACK_REPLY_MAX_CHARS: int = 3000

    # ---- Files sent with a reply -----------------------------------------
    # WhatsApp and text messages can't be handed a file; Twilio fetches
    # it from a link on PUBLIC_BASE_URL. Each link names one file, is
    # signed with a key derived from SESSION_SECRET_KEY, and stops
    # working after this many seconds.
    AI_FILE_LINK_TTL_SECONDS: int = 900

    # ---- Monitoring tasks (Avi's standing research jobs) ---------------
    # AI-owned tasks of kind "monitoring" run on a cron schedule. The
    # scheduler is a single asyncio loop in
    # ``services/monitoring_scheduler.py`` that wakes every
    # ``AI_MONITORING_TICK_SECONDS`` and submits any due task to the
    # shared background-agent pool. Disable to keep monitoring tasks in
    # the database but skip auto-running them (manual "Run now" still
    # works).
    AI_MONITORING_ENABLED: bool = True
    # How often the scheduler wakes to look for due tasks. 30 s is
    # plenty given the smallest cron resolution is one minute; the
    # only reason to lower this is to make "Run now" feel more
    # responsive on a quiet system (the immediate-run path doesn't
    # depend on the tick).
    AI_MONITORING_TICK_SECONDS: int = 30
    # Default cron expression applied to a new monitoring task when the
    # creator (UI or AI tool) doesn't specify one. Daily at 9am family-
    # local-time is a sensible "get me a fresh briefing each morning"
    # default. Standard 5-field cron: minute, hour, day-of-month,
    # month, day-of-week.
    AI_MONITORING_DEFAULT_CRON: str = "0 9 * * *"
    # Hard ceiling on a single monitoring run's wall-clock time. A
    # runaway research job could otherwise tie up an agent worker
    # forever. The agent loop already enforces per-tool timeouts and
    # ``DEFAULT_MAX_STEPS`` cycles, this is the belt to that
    # suspenders.
    AI_MONITORING_RUN_TIMEOUT_SECONDS: int = 600
    # Max agent reasoning cycles allowed inside a single monitoring
    # run. Chat turns default to ``DEFAULT_MAX_STEPS=5``, but a
    # monitoring job typically needs more — search, read the
    # synthesis, attach citations, post a comment, write the final
    # narrative — and overflowing the budget surfaces as a
    # ``last_run_status='error'`` even when most of the useful work
    # already landed. 10 gives comfortable headroom without letting
    # a wedged agent burn unbounded Ollama time.
    AI_MONITORING_MAX_STEPS: int = 10

    # ---- Web search (for Avi's research tools) -------------------------
    # Pluggable provider behind ``integrations/web_search.py``. Set
    # ``gemini`` (default — uses the existing ``GEMINI_API_KEY`` and
    # Gemini's ``google_search`` tool grounding), ``brave``, ``tavily``,
    # or leave empty to disable the ``web_search`` tool entirely (the
    # agent will say "search not configured" instead of crashing).
    # Adding a new provider is one adapter file.
    FA_SEARCH_PROVIDER: str = "gemini"
    # Brave Search API key — get one free at
    # https://api.search.brave.com (2k queries/mo on the free tier).
    BRAVE_SEARCH_API_KEY: Optional[str] = None
    # Tavily API key — https://tavily.com — purpose-built for AI
    # agents (returns extracted page content alongside the SERP).
    TAVILY_API_KEY: Optional[str] = None
    # Default page size for ``web_search``. The model can request more
    # via the tool args; this is just what it gets when it doesn't ask.
    AI_WEB_SEARCH_DEFAULT_LIMIT: int = 5

    # ---- Fine-tuned family-Q&A shortcut --------------------------------
    # When ON, every inbound user message is routed through a lightweight
    # classifier call to decide whether it can be answered by the
    # fine-tuned fast model alone (schema-aware, SQL-capable, trained
    # on Avi's voice) instead of the heavyweight agent loop. This is
    # the primary latency win for routine family questions: a ~1-3 s
    # answer from the custom model vs. 10-20 s from the 26B agent with
    # its fast-ack race. The heavy agent remains the escalation path
    # for anything the classifier rejects — multi-tool flows, inbound
    # attachments, web research, sensitive actions.
    #
    # See scripts/ai_training/ for the pipeline that produces the
    # custom model; AI_FAMILY_QA_MODEL is the Ollama tag that pipeline
    # registers (e.g. ``family-fast:latest``).
    AI_FAMILY_QA_SHORTCUT_ENABLED: bool = True
    # Ollama tag of an optional household-fine-tuned model. Empty
    # (default) falls back to :envvar:`AI_OLLAMA_FAST_MODEL` so
    # routine family-recall asks ("who lives here?", "what's Sarah's
    # email?") still skip the 26B without requiring the
    # ``scripts/ai_training/`` pipeline. After running
    # ``scripts/ai_training/3_fine_tune.sh`` set this to whatever the
    # script printed — typically ``<ollama_tag_base>:latest`` from
    # config.yaml — to swap in the custom voice.
    AI_FAMILY_QA_MODEL: str = ""
    # Hard cap on the classifier call. Grok is a remote round-trip
    # so this is wider than the old local-e2b 2.5 s budget.
    AI_FAMILY_QA_CLASSIFIER_TIMEOUT_S: float = 8.0
    # Hard cap on the fine-tuned model's chat response. At Q4_K_M on
    # a Mac Studio a 4B fine-tuned Gemma should stream its full reply
    # in 1-4 s warm; 15 s gives a cold path comfortable headroom
    # before we fall back to the heavy agent. Must be > than
    # AI_FAST_ACK_AFTER_SECONDS so the shortcut can beat the race.
    AI_FAMILY_QA_ANSWER_TIMEOUT_S: float = 30.0

    # Fast-path web-search shortcut. When enabled, every inbound user
    # message is first run through the lightweight Gemma classifier
    # (``api.ai.web_search_shortcut``); if it decides the message is
    # a pure web-lookup ask that needs no household context, we skip
    # the heavy agent loop entirely and stream Gemini's grounded
    # answer straight back to the user. Saves ~5-10 s per qualifying
    # turn (no heavy-model invocations, no tool round-trips). Falls
    # through to the normal agent path on classifier "no", on Gemini
    # error, or when the active provider isn't Gemini. Set false to
    # always go through the heavy agent.
    AI_WEB_SEARCH_SHORTCUT_ENABLED: bool = True
    # Hard cap on how long the fast-Gemma classifier may run before
    # we give up and fall through to the heavy agent. The classifier
    # is a one-token reply (`WEB` / `AGENT`) so a warm e2b should
    # finish in 200-500 ms; this cap is the safety net for a cold
    # load. Going over should be RARE — if you see it firing often,
    # the lifespan warmup isn't running or `keep_alive` got cleared.
    AI_WEB_SEARCH_SHORTCUT_CLASSIFIER_TIMEOUT_S: float = 8.0

    # ---- Fast-path action-intent shortcut ------------------------------
    # Routes known household action intents (add to calendar, add a
    # task, list tasks, etc.) to a lightweight model + a tiny per-intent
    # tool subset (1-3 tools) instead of the 21-tool heavy agent. Saves
    # ~20-90 s on simple action turns and — more importantly — STOPS the
    # heavy 26B from hallucinating "I added that" when its context window
    # is exhausted and it never actually called the tool. The classifier
    # returns one of CALENDAR_ADD / CALENDAR_LIST / TASK_ADD / TASK_LIST /
    # TASK_UPDATE / NONE and the heavy agent handles NONE plus every
    # surface failure path.
    AI_FAST_ACTION_SHORTCUT_ENABLED: bool = True
    # Answer unambiguous "what's on my calendar <day>" asks without the
    # classifier or tool-choice round trips (see ai/calendar_direct.py).
    AI_CALENDAR_DIRECT_ENABLED: bool = True
    # Ollama tag used for both the classifier AND the per-intent
    # micro-agent loop. Empty (default) falls back to
    # the fast tier of whichever provider answers. A provider-specific
    # tag (``grok-…``, ``claude-…`` or an Ollama tag) is only used by
    # that provider, if one model picks tools more reliably for your
    # household's phrasing.
    AI_FAST_ACTION_MODEL: str = ""
    # Hard cap on the classifier call. Same shape as the web-search
    # classifier — single-token reply, warm e2b in <500 ms; cap is the
    # cold-load safety net.
    AI_FAST_ACTION_CLASSIFIER_TIMEOUT_S: float = 8.0
    # Per-LLM-turn timeout inside the micro-agent loop. The fast model
    # only sees 1-3 tools and a slim prompt, so warm calls land in
    # 1-3 s; 30 s is the cold-load + busy-GPU safety net before we bail
    # to the heavy agent.
    AI_FAST_ACTION_TURN_TIMEOUT_S: float = 30.0
    # Hard cap on plan/execute cycles inside the micro-loop. Three is
    # enough for "lookup_person -> calendar_create_event -> final reply"
    # without leaving room for a confused model to thrash.
    AI_FAST_ACTION_MAX_STEPS: int = 3

    # ---- Inbound attachments (vision adapter) --------------------------
    # Master switch for the multi-channel attachment pipeline. When OFF
    # inbound images / PDFs / DOCX still get downloaded and stored, but
    # the agent prompt only sees the filename — no Gemini Vision call,
    # no PDF/DOCX text extraction. Useful kill-switch if Gemini quota
    # runs out or you're auditing model spend.
    AI_VISION_ENABLED: bool = True
    # Gemini model used to caption inbound images. Vision-capable text
    # models work here; ``gemini-2.5-flash`` is the cheapest sweet
    # spot (~1-2 s / image, generous free tier). Override to
    # ``gemini-2.5-pro`` only if you want richer captions and don't
    # mind the latency hit.
    AI_VISION_MODEL: str = "gemini-2.5-flash"
    # Hard upper bound on a single attachment's size, in bytes. Anything
    # bigger is stored on disk but skipped for analysis (we don't want
    # to hand a 50 MB JPEG to Gemini, and a 200-page PDF will hit the
    # context limit anyway). 20 MB matches the largest practical email
    # attachment most providers will accept.
    AI_ATTACHMENT_MAX_BYTES: int = 20 * 1024 * 1024
    # Per-message cap on the number of attachments we describe. Beyond
    # this we still persist them and drop a one-line ``[+N more
    # attachments not analysed]`` note into the prompt so the agent
    # stays aware. Prevents an inbound with 30 photos from spending 60 s
    # on Gemini Vision calls before the agent even starts.
    AI_ATTACHMENT_MAX_PER_MESSAGE: int = 6
    # When a message is nothing but photos / PDFs (no text), Avi OCRs
    # each one, works out what it is, and files it himself: identity
    # documents onto the holder's record, everything else into
    # Documents (linked to the person it's about, if any).
    AI_ATTACHMENT_AUTO_FILE_ENABLED: bool = True

    # ---- Database backup → Google Drive --------------------------------
    # Destination folder for the weekly pg_dump uploaded by
    # ``scripts/db_backup_to_gdrive.py`` (driven by the
    # ``com.familyassistant.dbbackup`` LaunchAgent on Sunday nights).
    # Paste the *folder URL* you see in the address bar after opening
    # the destination folder in Google Drive — e.g.
    # ``https://drive.google.com/drive/u/1/folders/<FOLDER_ID>``. The
    # uploader extracts the folder id from the tail of the path. Leave
    # unset to disable the upload step (the cron will still produce a
    # local dump under ``backups/``). The folder must be readable by
    # the Google account Avi authenticated with — easiest is to share
    # it with that account directly. We use the ``drive.file`` OAuth
    # scope, so Avi can only access files it creates inside the folder
    # (not anything else in your Drive).
    DB_BACKUP_GDRIVE: Optional[str] = None
    # First day of the week for this household: "sunday" (US calendars)
    # or "monday". Decides which dates Avi means by "this week" and
    # "next week" (see ai/time_context.py).
    WEEK_STARTS_ON: str = "sunday"
    # Background refresh + verify of Avi's Google grant (see
    # services/google_keepalive.py). Parents are alerted when it dies.
    GOOGLE_KEEPALIVE_ENABLED: bool = True
    GOOGLE_KEEPALIVE_INTERVAL_S: float = 3600.0
    # Local folder that a desktop sync client (Google Drive for desktop,
    # iCloud, an external disk) carries off this machine. Each backup is
    # copied here after the dump, independent of Avi's Google OAuth.
    # Unset = auto-detect Google Drive for desktop's "My Drive".
    DB_BACKUP_SYNC_DIR: Optional[str] = None
    DB_BACKUP_SYNC_KEEP: int = 4

    @property
    def backup_sync_dir(self) -> Optional[Path]:
        if self.DB_BACKUP_SYNC_DIR and self.DB_BACKUP_SYNC_DIR.strip():
            return Path(self.DB_BACKUP_SYNC_DIR.strip()).expanduser()
        my_drives = sorted(
            Path.home().glob("Library/CloudStorage/GoogleDrive-*/My Drive")
        )
        if not my_drives:
            return None
        return my_drives[0] / "Family Assistant Backups"

    @property
    def grok_api_key(self) -> Optional[str]:
        """Prefer ``GROK_API_KEY``; fall back to the xAI console alias."""
        return (self.GROK_API_KEY or self.XAI_API_KEY or "").strip() or None

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg2://{self.FA_DB_USER}:{self.FA_DB_PWD}"
            f"@{self.FA_DB_HOST}:{self.FA_DB_PORT}/{self.FA_DB_NAME}"
        )

    @property
    def storage_root(self) -> Path:
        p = Path(self.FA_STORAGE_ROOT)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def tts_model_dir(self) -> Path:
        p = Path(self.AI_TTS_MODEL_DIR)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def tts_cache_dir(self) -> Path:
        p = self.storage_root / "tts_cache"
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origins(self) -> List[str]:
        return [o.strip() for o in self.FA_CORS_ORIGINS.split(",") if o.strip()]

    @property
    def admin_emails(self) -> set[str]:
        """Lower-cased set of admin email addresses for fast membership tests."""
        return {
            e.strip().lower()
            for e in self.ADMIN_EMAILS.split(",")
            if e.strip()
        }

    @field_validator("FA_ENCRYPTION_KEY")
    @classmethod
    def _warn_if_unset(cls, v: str) -> str:
        # Allow empty at import time so alembic/CLI tools can run, but the
        # crypto module will hard-fail on first use if still unset.
        return v


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
