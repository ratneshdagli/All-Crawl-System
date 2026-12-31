from __future__ import annotations
import warnings
from typing import Literal, Optional, List, Dict, Union
from pydantic import BaseModel, Field, field_validator

_ACTION_KEYS = {"click", "wait_for", "scroll", "wait", "fill", "submit"}
WRITE_ACTIONS = {"fill", "submit"}      # change a page (type text, press a submit button): local, owner-only


from acs.config import DEFAULT_AI

class CrawlOptions(BaseModel):
    task: Literal["html", "text", "markdown", "visible_text", "screenshot", "metrics", "crawl", "endpoints",
                  "mobile"] = "html"
    stealth: Literal["auto", "none", "low", "medium", "high"] = "auto"
    wait_ms: int = Field(2000, ge=0, le=60000)
    mobile: bool = False
    max_pages: int = Field(1, ge=1)
    timeout: int = Field(30, ge=1, le=300)
    force_layer: Optional[str] = None
    proxy: Optional[str] = None
    use_cookies: bool = True
    allow_private: bool = False                                     # opt-in to localhost/RFC1918 targets
    screenshot_width: Optional[int] = Field(None, ge=320, le=3840)
    screenshot_quality: int = Field(70, ge=10, le=100)
    scroll: bool = False                       # scroll to the bottom before reading (lazy-loaded sections)
    main_content: bool = True                  # text/markdown: False = whole page, menus and footers included
    comments: bool = True                      # text/markdown of an article: False leaves out reader comments
    article: bool = False                      # text/markdown: the article body alone, no comments or added headline, never the whole-page fallback
    question: Optional[str] = Field(None, max_length=500)   # text/markdown: the passages that answer it, from anywhere on the page
    part: Optional[int] = Field(None, ge=1)                 # text/markdown: open one left-out part (see "folded")
    # Page steps for browser layers (fill and submit change pages: local only), e.g. [{"click": "a#contact-info"}, {"wait_for": ".modal"}].
    # Each step has one key: click (CSS selector) | wait_for (CSS selector) | scroll ("bottom" or pixels) | wait (ms).
    actions: Optional[List[Dict[str, Union[str, int, Dict[str, str]]]]] = Field(None, max_length=15)

    @field_validator("actions")
    @classmethod
    def _check_actions(cls, v):
        for a in v or []:
            if len(a) != 1 or next(iter(a)) not in _ACTION_KEYS:
                raise ValueError(f"each action needs exactly one of {sorted(_ACTION_KEYS)}, got {a}")
            k, arg = next(iter(a.items()))
            if k == "fill" and not (isinstance(arg, dict) and arg.get("selector") and "text" in arg):
                raise ValueError('fill needs {"fill": {"selector": "<css>", "text": "<text>"}}')
        return v


class CrawlRequest(CrawlOptions):
    url: str


class BatchRequest(CrawlOptions):
    urls: List[str] = Field(..., min_length=1, max_length=1000)
    concurrency: int = Field(5, ge=1, le=50)
    webhook_url: Optional[str] = None   # POST results here when batch completes


class PageMetrics(BaseModel):
    weight_bytes: Optional[int] = None   # total transfer (HTML + CSS + JS + images)
    html_bytes: Optional[int] = None     # HTML document only
    title: Optional[str] = None
    meta_description: Optional[str] = None
    h1_count: int = 0
    h1_texts: List[str] = []
    img_count: int = 0
    img_no_alt_count: int = 0
    img_big_count: int = 0          # distinct src, width attr > 200 px
    img_big_no_alt_count: int = 0   # only truly missing alt (not alt="")
    img_big_offenders: Optional[List[dict]] = None   # first 5 big imgs with missing/empty alt
    structured_data_types: List[str] = []
    has_add_to_cart: bool = False
    canonical: Optional[str] = None
    og_image: Optional[str] = None
    scroll_width: Optional[int] = None
    scroll_height: Optional[int] = None
    viewport_width: Optional[int] = None
    viewport_height: Optional[int] = None
    request_count: Optional[int] = None   # network requests the page made
    fcp_ms: Optional[int] = None          # first contentful paint
    lcp_ms: Optional[int] = None          # largest contentful paint
    load_ms: Optional[int] = None         # load event
    partial: Optional[str] = None         # set when the page was too heavy to finish: values are what was collected


class CrawlResult(BaseModel):
    url: str
    task: str
    success: bool
    layer: str
    html: Optional[str] = None
    screenshot_b64: Optional[str] = None
    metrics: Optional[PageMetrics] = None
    links: Optional[List[str]] = None
    status_code: Optional[int] = None
    error: Optional[str] = None
    latency_ms: int = 0
    layers_tried: List[str] = []
    captcha: Optional[str] = None      # captcha type seen/solved, e.g. "recaptcha_v2:solved"
    extracted: Optional[dict] = None   # structured data from the Claude vision layer
    challenge_detected: bool = False   # bot wall / CAPTCHA seen; escalation stopped
    escalation_log: List[str] = []     # ["curl_cffi: timeout", "httpx: 403"] etc.
    cached: bool = False               # True when result was served from in-memory cache
    dom_metrics: Optional[dict] = None # live DOM snapshot from the layer's browser pass
    content_type: Optional[str] = None # response Content-Type when the layer knows it
    # high | low | login_wall | js_required — how complete this copy looks
    content_confidence: Optional[str] = None
    agent_warning: Optional[str] = None  # the page holds text addressed to AI agents
    final_url: Optional[str] = None      # where redirects ended, when the layer knows it
    page_note: Optional[str] = None      # this may not be the page that was asked for
    folded: Optional[List[str]] = None   # text/markdown: what was left out; crawl again with part=N to read one


class HealthResponse(BaseModel):
    status: str
    layers: Dict[str, bool]
    missing: Dict[str, str] = {}
    features: Dict[str, bool] = {}
    cooldowns: Dict[str, int] = {}     # layer -> seconds left in global timeout cooldown
    limits: Dict[str, float] = {}      # machine-wide browser/memory limits and current free memory
    offload: Dict = {}                 # second-PC offload: mode, what the worker last said, counts


class AgentRequest(BaseModel):
    url: str
    task: str = "extract main content and key information"
    max_steps: int = Field(20, ge=1, le=50)
    timeout: int = Field(120, ge=10, le=300)
    ai_backend: Literal["claude", "gemini", "groq", "lmstudio"] = DEFAULT_AI
    ai_model: Optional[str] = None
    accurate: bool = False              # one more, stronger check of a "success" before it is reported
    lmstudio_url: str = "http://localhost:1235/v1"
    use_cdp: bool = False               # use user's real Chrome via CDP
    cdp_url: str = "http://localhost:9222"


with warnings.catch_warnings():     # `schema_json` is part of the API; pydantic warns that it hides an old method
    warnings.filterwarnings("ignore", message='Field name "schema_json"')

    class ExtractRequest(BaseModel):
        url: Optional[str] = None           # crawl this URL first if html not provided
        html: Optional[str] = None          # use pre-fetched HTML
        instruction: str                    # e.g. "extract all product names and prices as JSON"
        schema_json: Optional[str] = None  # optional JSON Schema for structured output
        ai_backend: Literal["claude", "gemini", "groq", "lmstudio"] = DEFAULT_AI
        ai_model: Optional[str] = None
        lmstudio_url: str = "http://localhost:1235/v1"


class SpiderRequest(BaseModel):
    url: str
    depth: int = Field(2, ge=1, le=5)
    max_pages: int = Field(50, ge=1, le=500)
    stealth: str = "auto"
    include: Optional[List[str]] = None   # regex patterns to include
    exclude: Optional[List[str]] = None   # regex patterns to exclude
    follow_pagination: bool = True        # follow rel=next / "Next" links at same depth


class ScheduleRequest(BaseModel):
    url: str
    task: str = "html"
    stealth: str = "auto"
    cron: str = "0 * * * *"              # cron expression (default: every hour)
    webhook_url: Optional[str] = None


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    max_results: int = Field(10, ge=1, le=50)
    language: str = "en"
    # Bug 14: accept both "google,bing" string and ["google","bing"] list
    engines: Optional[Union[str, List[str]]] = None
    kind: Literal["web", "video"] = "web"   # "video" = YouTube videos with channel, length and views


class SearchResult(BaseModel):
    title: str
    url: str
    content: str = ""
    engine: str = ""
    score: float = 0
    channel: Optional[str] = None           # video results only
    duration_s: Optional[float] = None
    views: Optional[int] = None


class SearchResponse(BaseModel):
    query: str
    results: List[SearchResult]
    total: int


class ResearchRequest(BaseModel):
    query: str = Field(..., min_length=1)
    max_results: int = Field(5, ge=1, le=20)  # top N search results to crawl
    task: Literal["html", "text", "markdown"] = "text"
    stealth: str = "auto"
    language: str = "en"
    per_page_chars: int = 4000  # max chars of content per result page (0 = unlimited)
    mode: Literal["pages", "answer", "deep"] = "pages"  # answer = also a cited answer; deep = may search again first


class BatchRequest2(BaseModel):
    """BatchRequest with webhook support — kept separate to not break existing BatchRequest."""
    pass
