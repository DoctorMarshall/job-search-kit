"""Personal settings for job-search-kit: TEMPLATE with a made-up candidate (Alex Example, Warsaw).

Copy the whole folder:  cp -r personal.example personal   (personal/ is git-ignored), then edit
personal/jobkit_settings.py. Every tool reads this file through jobkit.py. Paths may use ~; relative
paths are relative to this file's folder, so the sample data next to it works out of the box.
"""
import re

# ================================================================ AI provider (digest grading)
LLM_PROVIDER = "claude"                 # claude | openrouter
OPENROUTER_MODEL = "anthropic/claude-haiku-4.5"

# ================================================================ who and where (paths may use ~)
CANDIDATE_NAME = "Alex Example"
DIGEST_DATA = "digest"                    # digest state.json, cache/, reports/, profile.md, last-run.txt, run.log, .claude-token
TRACKER_DATA = "tracker"                 # applications.json, patch-*.json, last-error.log
CV_ROOT = "cvs"                           # one folder per <Company>/<Role>/ ; folders starting with _ are tools/data
CV_PROFILE_DIR = "cvs/_profile"           # master-profile.yaml, RULES-SHORT.md, DIGEST.md, archetypes/
CV_INBOX = "cvs/_inbox"                   # QUESTIONS.md, TAB-CHECK-*.md
CV_PHOTO = "cvs/_profile/photo.jpeg"     # optional; copied next to each generated cv.html
BUILDER_BRIEF = "cvs/_inbox/BUILDER-BRIEF.md"   # filled-in copy of cv/prompts/BUILDER-BRIEF.md

# ================================================================ CV generator (cv/generate_cv.py)
# Employer role ids from master-profile.yaml, in CV order, split over the two pages.
CV_PAGE1_ROLES = ["acme-lead", "acme-dev"]
CV_PAGE2_ROLES = ["beta-dev"]
# make_digest.py: id prefixes that are shared, not role-specific
DIGEST_GENERIC_PREFIXES = {'pf', 'st', 't', 'gap', 'edu', 'lang', 'acme', 'beta', 'sp'}

# ================================================================ daily digest (digest/jobs.py)
TITLE_OK = re.compile(r"""(
  engineering\s+manager|manager,?\s+(software\s+)?engineering|head\s+of\s+(engineering|technology|software|development|platform|ai|tech)|
  director\s+(of\s+)?(engineering|software|technology)|vp\s+(of\s+)?engineering|\bcto\b|
  tech(nical)?\s+lead|team\s+lead|lead\s+(software|backend|back-end|full.?stack|node|typescript|developer|engineer|architect)|
  engineering\s+lead|principal\s+(software\s+)?(engineer|architect|developer)|staff\s+(software\s+)?engineer|
  (solution|solutions|software|enterprise|integration|cloud|technical|platform|aws|application|system|systems)\s+architect|architekt|
  kierownik\s+(zespo|dzia)|lider|
  senior\s+(backend|back-end|full.?stack|software|node|typescript|platform|cloud|ai|python)|
  (backend|back-end|full.?stack|node(\.js)?|typescript)\s+(engineer|developer).*(senior|lead|principal)|
  (ai|llm|ml|genai|agentic)\s+(engineer|lead|architect)|automation\s+(lead|architect|manager)|
  delivery\s+(manager|lead)|payments?\s+(engineer|lead|architect)|
  product\s+(manager|management|lead|owner|director|engineer)|head\s+of\s+product|director\s+(of\s+)?product|vp\s+(of\s+)?product|
  forward.?deployed\s+engineer|ai\s+(solutions?|product)\s+(engineer|manager|lead|architect)|solutions?\s+engineer
)""", re.I | re.X)
TITLE_BAD = re.compile(r"\b(junior|intern|internship|trainee|traineeships?|sta[zż]|student|graduate|regular|mid(-level)?|"
                       r"sales|account\s+exec|recruit|marketing|nurse|driver|warehouse|teacher)\b", re.I)
# remote jobs must be open to someone living in Poland
REMOTE_OK = re.compile(r"worldwide|anywhere|global|international|europe|\beu\b|emea|poland|polska|cet|cest|"
                       r"\bremote\b$|^remote$|all\s+countries", re.I)
CITIZEN_BAD = re.compile(r"security\s+clearance|\bclearance\b|ts/sci|\bsecret\s+clearance|(u\.?s\.?|uk|british)\s+citizen|"
                         r"citizens?\s+only|must\s+(already\s+)?(have|hold)\s+the\s+right\s+to\s+work", re.I)
REMOTE_BAD_ONLY = re.compile(r"^(us|usa|united states|u\.s\.|canada|uk|united kingdom|latam|latin america|india|"
                             r"australia|brazil|mexico|germany|philippines|apac|north america|americas)( only)?$", re.I)

KEYWORDS = {  # weight: matched in title + tags + location
    3: ["typescript", "node", "aws", "serverless", "payments", "payment", "fintech", "stablecoin", "crypto",
        "blockchain", "web3", "kyc", "banking", "engineering manager", "head of engineering", "architect",
        "lambda", "dynamodb", "card", "settlement", "digital assets", "custody"],
    2: ["react", "react native", "lead", "principal", "ai", "llm", "agent", "agentic", "automation",
        "platform", "python", "kubernetes", "integration", "api", "full stack", "fullstack", "backend",
        "regulated", "compliance", "finance", "director", "staff", "manager", "c#", ".net", "postgres", "warszawa",
        "warsaw", "product manager", "product engineer", "product owner", "digital euro", "ecb"],
    -3: ["java ", "java,", "(java)", "php", "golang", " go ", "scala", "ruby", "c++", "embedded", "sap ",
         "salesforce", "android", "ios", "qa ", "tester", "sdet", "devops engineer", "data scientist",
         "security engineer", "network"],
}


LI_QUERIES = ["engineering manager", "head of engineering", "tech lead", "solution architect", "software architect",
              "principal engineer", "senior backend typescript", "senior node.js", "full stack typescript",
              "fintech engineering", "payments engineer", "AI engineer", "delivery manager",
              "product manager", "technical product manager", "AI product manager", "product engineer", "forward deployed engineer",
              "AI architect", "system architect"]


# Hard exclusion: places never shown (on-site, hybrid, or remote limited to them). This pattern matches nothing.
EXCLUDED_COUNTRY_RX = re.compile(r"(?!x)x")


LI_HUB_QUERIES = {"engineering manager", "head of engineering", "solution architect", "AI product manager"}


# LinkedIn guest search: (query-string part, mode). The first two are read 3 pages deep.
LI_PLACES = [("location=Warsaw%2C%20Mazowieckie%2C%20Poland", ""),
             ("location=Poland", ""),
             ("geoId=92000000&f_WT=2", "remote")]
# relocation hubs, searched only for LI_HUB_QUERIES to keep runtime down
LI_RELOCATION_HUBS = ["Zurich, Switzerland", "Oslo, Norway", "London, United Kingdom", "New York, United States",
             "San Francisco, United States", "Singapore", "Tokyo, Japan", "Shanghai, China", "Dubai, United Arab Emirates",
                      "Sydney, Australia"]


WELLFOUND_ROLES = ["engineering-manager", "software-architect", "solutions-architect", "backend-engineer", "full-stack-engineer",
            "software-engineer", "machine-learning-engineer", "devops-engineer"]


CHROME_TITLE_RX = ("engineering manager|head of|director|cto|tech(nical)? lead|team lead|lead |principal|staff|architect|"
                   "architekt|kierownik|lider|senior (backend|back-end|full|software|node|typescript|platform|cloud|ai|python)|"
                   "(ai|llm|genai) (engineer|lead|architect)|delivery manager|engineering lead")


# pages read through Claude in Chrome: (site, url); site is "pracuj" or "theprotocol"
CHROME_PAGES = [("pracuj", "https://it.pracuj.pl/praca/warszawa;wp?rd=0&pd=1"),
                ("pracuj", "https://it.pracuj.pl/praca?pd=1&wm=home-office"),
                ("theprotocol", "https://theprotocol.it/filtry/warszawa;wp/senior,lead,manager;p?sort=date"),
                ("theprotocol", "https://theprotocol.it/filtry/senior,lead,manager;p/zdalna;rw?sort=date")]


POSTKILO_FAMILIES = ["eng-management", "backend", "fullstack", "software", "solutions"]


# Companies to watch: name: (ats, slug). ats = lever | lever-eu | greenhouse | ashby (public job-board JSON, no login).
WATCHLIST = {
    "GitLab": ("greenhouse", "gitlab"),
}


KPMG_QUERIES = ["architect", "EU institutions", "public sector", "digital euro", "payments", "product manager", "artificial intelligence",
                "engineering manager", "technology lead", "delivery lead", "blockchain"]


# Sites that block scripts: one click opens the right search in your browser.
MANUAL_FALLBACK = [
    ("pracuj.pl: IT, Warsaw + remote, senior/manager, last 24h",
     "https://it.pracuj.pl/praca/warszawa;wp?rd=0&et=4%2C18%2C19&pd=1&wm=home-office%2Chybrid%2Cfull-office"),
    ("pracuj.pl: remote, senior/manager, last 24h", "https://it.pracuj.pl/praca?et=4%2C18%2C19&pd=1&wm=home-office"),
    ("theprotocol.it: Warsaw + remote, senior/lead/manager", "https://theprotocol.it/filtry/warszawa;wp/senior,lead,manager;p/zdalna,hybrydowa,stacjonarna;rw?sort=date"),
]


# Drop jobs that REQUIRE one of these languages; 'nice to have' stays.
BLOCKED_LANGUAGES = r"german|deutsch|french|fran[cç]ais|dutch|nederlands|norwegian|norsk|swedish|svenska|danish|dansk|finnish|suomi|japanese|mandarin|chinese|cantonese|korean|arabic|spanish|espa[nñ]ol|portuguese|italian|italiano|russian|czech|hungarian|turkish|hebrew"


COUNTRIES = [  # (regex, country, visa note for a Polish/EU citizen)
    (r"norway|norge|oslo|bergen|stavanger", "Norway", "EEA: no visa for EU citizens, register on arrival"),
    (r"switzerland|schweiz|suisse|zurich|zürich|geneva|genève|basel|bern\b|zug\b|lausanne|\bch\b", "Switzerland", "EU/EFTA permit (B/L) via employer, quota-limited"),
    (r"united kingdom|\buk\b|england|scotland|london|manchester|edinburgh|cambridge|bristol|leeds|birmingham|glasgow|belfast|cardiff", "United Kingdom", "visa sponsorship needed (Skilled Worker)"),
    (r"united states|\busa?\b|new york|san francisco|seattle|austin|boston|chicago|los angeles|california|texas|washington|atlanta|denver|miami", "United States", "work visa needed (H-1B/O-1/L-1), hard"),
    (r"canada|toronto|vancouver|montreal|ottawa|calgary", "Canada", "work permit needed (LMIA / Express Entry)"),
    (r"china|shanghai|beijing|shenzhen|guangzhou|hong kong", "China / HK", "Z visa via employer; HK needs GEP"),
    (r"japan|tokyo|osaka|kyoto", "Japan", "Engineer/HSP visa via employer"),
    (r"singapore", "Singapore", "Employment Pass via employer"),
    (r"united arab emirates|\buae\b|dubai|abu dhabi|sharjah", "UAE", "employer-sponsored residence visa (easy)"),
    (r"saudi|riyadh|jeddah|qatar|doha|bahrain|kuwait|oman|muscat", "Gulf", "employer-sponsored work visa"),
    (r"australia|sydney|melbourne|brisbane|perth|canberra", "Australia", "sponsored visa needed (482 / 186)"),
    (r"new zealand|auckland|wellington", "New Zealand", "work visa needed (AEWV)"),
    (r"india|bangalore|bengaluru|mumbai|pune|hyderabad|delhi", "India", "employment visa via employer"),
    (r"korea|seoul|taiwan|taipei|thailand|bangkok|vietnam|malaysia|kuala lumpur|indonesia|jakarta|philippines|manila", "Asia", "work visa via employer"),
    (r"brazil|são paulo|sao paulo|mexico|argentina|buenos aires|chile|santiago|colombia|bogot|costa rica|panama|uruguay|peru\b|lima\b", "Latin America", "work visa needed (varies)"),
    (r"turkey|türkiye|istanbul|israel|tel aviv|egypt|cairo|south africa|cape town|morocco|casablanca|kenya|nairobi|ukraine|serbia|belgrade|tbilisi|armenia|albania|montenegro", "Other", "check visa rules"),
]


# Rule score bonus when title/tags/location mention the home city (text is lower-cased).
HOME_BONUS_RX = re.compile(r"warsz|warsaw")
# Wellfound on-site jobs: keep only these locations.
HOME_ONSITE_RX = re.compile(r"poland|polska|warsaw|warszawa", re.I)
BULLDOG_PATHS = ["s/city,Warszawa", "s/remote,true"]
INDEED_COUNTRY = "poland"
INDEED_LOCATIONS = ["Warszawa", None]       # None = whole country
INDEED_QUERIES = ["engineering manager", "tech lead", "solution architect", "software architect", "senior backend",
                  "senior node.js", "typescript", "head of engineering", "AI engineer", "delivery manager"]

# A technology the candidate will not work with: required -> dropped before grading (EXCLUDED_TECH_RX = None disables it).
EXCLUDED_TECH_NAME = "PHP"
EXCLUDED_TECH_RX = re.compile(r"\bphp\b", re.I)
EXCLUDED_TECH_ALT_RX = re.compile(r"\b(node(\.?js)?|typescript|python|go(lang)?)\b", re.I)   # "PHP or <alt>" is kept

# Sentences inserted into the grading prompts (Haiku first pass, Sonnet verify pass). End each with a space.
GRADE_RELOCATION = "RELOCATION: only Poland or remote; grade X for on-site/hybrid roles elsewhere. "
GRADE_EXCLUSIONS = "PHP: the candidate does NOT do PHP; if PHP is required (not one of several accepted languages) grade X. "
GRADE_LANGUAGE = ("LANGUAGE: the candidate speaks only Polish and English: grade C or X if another language is required, "
                  "nice-to-have is fine. ")
VERIFY_EXCLUSIONS = "the candidate does NOT do PHP: if PHP is required (not one of several accepted languages), grade C and write 'requires PHP'; "

# ================================================================ application tracker (tracker/tracker.py)
# Dashed reference lines on the rates chart: (PLN per hour, or a rate dict like the tracker's), label
TRACKER_RATE_REFS = [(150, "your usual ask"), ({"lo": 600, "cur": "EUR", "unit": "day"}, "best offer")]
