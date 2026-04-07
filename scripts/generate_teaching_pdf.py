"""
Generate a teaching PDF about the Voyage / Viajes Bumeran Polaris project.

Audience: a CS bachelor's student learning how real AI applications get built.
Tone: professor explaining the project from origin to current state, with the
"why" behind each decision and the bugs we learned from along the way.

Run from project root:
    python scripts/generate_teaching_pdf.py
"""

from fpdf import FPDF
from datetime import datetime

OUTPUT = "voyage_teaching_guide.pdf"

# ─── Colors (Voyage palette) ────────────────────────────────────────────────
PURPLE = (99, 91, 255)
PURPLE_DARK = (76, 70, 196)
INK = (10, 10, 10)
GRAY_DARK = (68, 68, 68)
GRAY = (136, 136, 136)
GRAY_LIGHT = (240, 240, 240)
CALLOUT_BG = (245, 244, 255)
CODE_BG = (245, 245, 247)
ACCENT_GREEN = (0, 117, 84)


_TR = str.maketrans({
    "\u2014": "-",   # em-dash
    "\u2013": "-",   # en-dash
    "\u2018": "'",   # left single quote
    "\u2019": "'",   # right single quote
    "\u201c": '"',   # left double quote
    "\u201d": '"',   # right double quote
    "\u2026": "...", # ellipsis
    "\u00a0": " ",   # nbsp
    "\u2022": "-",   # bullet (we draw our own)
})


def _s(text):
    if text is None:
        return ""
    return str(text).translate(_TR)


class Doc(FPDF):
    def __init__(self):
        super().__init__()
        self.set_auto_page_break(auto=True, margin=20)
        self.set_margins(left=20, top=20, right=20)
        self.alias_nb_pages()

    # Override the two text-rendering methods so every string is sanitized.
    def cell(self, w=0, h=0, text="", *args, **kwargs):
        return super().cell(w, h, _s(text), *args, **kwargs)

    def multi_cell(self, w, h, text="", *args, **kwargs):
        return super().multi_cell(w, h, _s(text), *args, **kwargs)

    # ── Page footer ─────────────────────────────────────────────────────
    def footer(self):
        if self.page_no() == 1:
            return  # No footer on the cover
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(*GRAY)
        self.cell(0, 10, f"Voyage — Teaching Guide   |   Page {self.page_no()} of {{nb}}",
                  align="C")

    # ── Helpers ─────────────────────────────────────────────────────────
    def h1(self, text):
        self.add_page()
        self.set_text_color(*PURPLE)
        self.set_font("Helvetica", "B", 22)
        self.ln(8)
        self.cell(0, 12, text, ln=True)
        self.set_draw_color(*PURPLE)
        self.set_line_width(0.6)
        self.line(self.l_margin, self.get_y() + 1, self.l_margin + 30, self.get_y() + 1)
        self.ln(8)
        self.set_text_color(*INK)

    def h2(self, text):
        self.ln(4)
        self.set_text_color(*PURPLE_DARK)
        self.set_font("Helvetica", "B", 14)
        self.cell(0, 8, text, ln=True)
        self.ln(2)
        self.set_text_color(*INK)

    def h3(self, text):
        self.ln(2)
        self.set_text_color(*INK)
        self.set_font("Helvetica", "B", 11)
        self.cell(0, 6, text, ln=True)
        self.ln(1)

    def body(self, text):
        self.set_text_color(*GRAY_DARK)
        self.set_font("Helvetica", "", 10.5)
        self.multi_cell(0, 5.6, text)
        self.ln(2)

    def bullet(self, text):
        self.set_text_color(*GRAY_DARK)
        self.set_font("Helvetica", "", 10.5)
        x_start = self.get_x()
        self.cell(5, 5.6, "")
        self.set_font("Helvetica", "B", 10.5)
        self.cell(3, 5.6, "•")
        self.set_font("Helvetica", "", 10.5)
        # multi_cell auto-wraps; need to set the available width
        avail = self.w - self.r_margin - self.get_x()
        self.multi_cell(avail, 5.6, text)
        self.set_x(x_start)
        self.ln(0.5)

    def callout(self, title, text):
        self.ln(2)
        x, y = self.get_x(), self.get_y()
        # Estimate height
        self.set_font("Helvetica", "", 10)
        # First measure with a dummy multi_cell
        lines_text = text
        # Draw background box (we'll size by content via multi_cell)
        self.set_fill_color(*CALLOUT_BG)
        self.set_draw_color(*PURPLE)
        self.set_line_width(0.3)
        # Box: render content first into a temporary measure by guessing
        # Use a simple approach: render into a fixed-height container by
        # using multi_cell with border + fill.
        self.set_x(self.l_margin)
        # Title
        self.set_text_color(*PURPLE)
        self.set_font("Helvetica", "B", 10)
        # Manual padded box: draw rect after computing height.
        # Use start_y to track.
        start_y = self.get_y()
        self.set_xy(x + 4, start_y + 3)
        self.cell(0, 5, title, ln=True)
        self.set_x(x + 4)
        self.set_text_color(*GRAY_DARK)
        self.set_font("Helvetica", "", 10)
        self.multi_cell(self.w - self.r_margin - x - 8, 5, text)
        end_y = self.get_y() + 3
        # Now draw the rectangle behind
        self.set_fill_color(*CALLOUT_BG)
        self.set_draw_color(*PURPLE)
        # Re-render: we need to draw rectangle BEFORE text. Workaround:
        # save and re-render. Easier: draw rect now and accept overlap is
        # behind because fpdf z-order is draw-order. We'll just draw a
        # bordered rect AFTER content; it will be on top of fill but not
        # text. That's fine because we don't fill again — just border.
        self.rect(x, start_y, self.w - self.r_margin - x, end_y - start_y, "D")
        self.set_y(end_y + 2)
        self.set_text_color(*INK)

    def code_block(self, code):
        """Render a small code snippet in a gray box."""
        self.ln(2)
        self.set_font("Courier", "", 9)
        lines = code.strip("\n").split("\n")
        line_h = 4.6
        pad = 3
        h = line_h * len(lines) + pad * 2
        x, y = self.l_margin, self.get_y()
        self.set_fill_color(*CODE_BG)
        self.set_draw_color(220, 220, 230)
        self.rect(x, y, self.w - self.r_margin - x, h, "DF")
        self.set_text_color(*INK)
        cy = y + pad
        for line in lines:
            self.set_xy(x + pad, cy)
            self.cell(0, line_h, line)
            cy += line_h
        self.set_y(y + h + 2)
        self.set_text_color(*GRAY_DARK)
        self.set_font("Helvetica", "", 10.5)

    def quote(self, text):
        self.ln(2)
        x, y = self.get_x(), self.get_y()
        self.set_draw_color(*PURPLE)
        self.set_line_width(1.5)
        self.line(x, y + 1, x, y + 16)
        self.set_line_width(0.2)
        self.set_xy(x + 5, y)
        self.set_text_color(*GRAY_DARK)
        self.set_font("Helvetica", "I", 11)
        self.multi_cell(self.w - self.r_margin - x - 5, 5.6, text)
        self.ln(2)
        self.set_text_color(*INK)

    def kv(self, key, val):
        self.set_x(self.l_margin)
        self.set_font("Helvetica", "B", 10)
        self.set_text_color(*INK)
        self.cell(45, 6, key)
        self.set_font("Helvetica", "", 10)
        self.set_text_color(*GRAY_DARK)
        avail = self.w - self.r_margin - self.get_x()
        self.multi_cell(avail, 6, val)
        self.ln(1)


# ────────────────────────────────────────────────────────────────────────────
# Build the document
# ────────────────────────────────────────────────────────────────────────────

doc = Doc()

# ─── COVER ──────────────────────────────────────────────────────────────────
doc.add_page()
doc.set_fill_color(*PURPLE)
doc.rect(0, 0, doc.w, 80, "F")

doc.set_text_color(255, 255, 255)
doc.set_font("Helvetica", "B", 10)
doc.set_xy(20, 25)
doc.cell(0, 5, "VOYAGE  |  TRAVEL AI PLATFORM")
doc.set_font("Helvetica", "B", 32)
doc.set_xy(20, 35)
doc.cell(0, 14, "Building an AI Agent")
doc.set_xy(20, 50)
doc.cell(0, 14, "for Travel Agencies")
doc.set_font("Helvetica", "", 12)
doc.set_xy(20, 66)
doc.cell(0, 6, "A teaching guide — from first idea to production")

doc.set_text_color(*INK)
doc.set_xy(20, 110)
doc.set_font("Helvetica", "B", 14)
doc.cell(0, 8, "What you will learn", ln=True)
doc.ln(2)

doc.set_font("Helvetica", "", 11)
doc.set_text_color(*GRAY_DARK)
learning_points = [
    "How a real AI application is structured end to end",
    "How LLMs (Claude) become useful through prompt engineering, not magic",
    "Why we picked each tool: Flask, Next.js, PostgreSQL, Twilio, Railway, Vercel",
    "How multi-tenancy turns a one-customer app into a SaaS product",
    "The actual bugs we hit in production and what each one teaches",
    "What is finished, what is in progress, and what comes next",
]
for p in learning_points:
    doc.set_x(22)
    doc.set_font("Helvetica", "B", 11)
    doc.set_text_color(*PURPLE)
    doc.cell(5, 6, "•")
    doc.set_font("Helvetica", "", 11)
    doc.set_text_color(*GRAY_DARK)
    doc.multi_cell(0, 6, p)

doc.set_y(230)
doc.set_draw_color(*PURPLE)
doc.set_line_width(0.4)
doc.line(20, 232, doc.w - 20, 232)
doc.set_xy(20, 236)
doc.set_font("Helvetica", "I", 10)
doc.set_text_color(*GRAY)
doc.cell(0, 5, f"Prepared {datetime.now().strftime('%B %Y')}")
doc.set_xy(20, 242)
doc.cell(0, 5, "For students of Computer Science & AI Applications")

# ─── TABLE OF CONTENTS ──────────────────────────────────────────────────────
doc.h1("Contents")
toc = [
    ("1.  Where this project came from", "The real-world problem and the user behind it"),
    ("2.  The big picture: how the system fits together", "Architecture, components, and how data flows"),
    ("3.  Choosing the tools — and why each one won", "The decision log behind every layer"),
    ("4.  The brain: how the AI actually works", "Prompt engineering, conversation state, and why we don't fine-tune"),
    ("5.  Multi-tenancy: turning one app into a SaaS", "Tenants, routing, isolation, and the trap we fell into"),
    ("6.  Real bugs, real lessons", "Five production incidents and what they taught us"),
    ("7.  Where we are and what is left", "Done, in progress, and the V2 roadmap"),
    ("8.  Skills checklist for the student", "What to study to do this kind of work yourself"),
]
for title, sub in toc:
    doc.set_text_color(*INK)
    doc.set_font("Helvetica", "B", 11)
    doc.cell(0, 6, title, ln=True)
    doc.set_text_color(*GRAY)
    doc.set_font("Helvetica", "I", 9.5)
    doc.cell(0, 5, "    " + sub, ln=True)
    doc.ln(2)

# ─── CHAPTER 1 — ORIGIN ────────────────────────────────────────────────────
doc.h1("1. Where this project came from")

doc.body(
    "Every good software project starts with a real person and a real problem. "
    "This one started with a travel agency owner who runs a franchise of a national "
    "Mexican travel agency. His customers contact him on WhatsApp, the way most "
    "people in Mexico contact every business. They send a vague message like "
    "\"hola, quiero ir a Cancún\" and the agent has to start asking questions: "
    "how many people, what dates, what kind of hotel, with flights or without. "
    "Once he has all the information, he opens the supplier portal, types the "
    "search by hand, copies the prices, and sends them back as a quote."
)
doc.body(
    "This back-and-forth happens dozens of times a day. Most of those conversations "
    "never turn into a sale. The agent burns hours typing the same questions. "
    "Whenever he closes a sale, the margin is small because the franchise contract "
    "limits what he can charge. He needed leverage."
)

doc.quote(
    "\"I want a system that talks to my customers on WhatsApp, asks the right "
    "questions, and prepares the quote so I only have to confirm and send.\""
)

doc.body(
    "That single sentence is the entire product. Everything we built — the AI, "
    "the multi-tenant database, the dashboards, the Stripe billing, the admin "
    "panel — exists to fulfill that one request and to let other franchisees "
    "use the same tool."
)

doc.h2("Why this is a good first AI project to study")
doc.body(
    "It is small enough to understand in a single sitting, but it touches every "
    "layer of a modern AI application: a public webhook, an LLM call, a database, "
    "a frontend dashboard, authentication, payments, and a deployment pipeline. "
    "Most academic exercises stop at \"call the OpenAI API and print the result.\" "
    "Real applications start where those exercises stop."
)

doc.callout(
    "Lesson 1",
    "An AI feature is only useful when it lives inside a normal application. The "
    "interesting work is rarely the model call itself — it is everything that "
    "happens before and after it: capturing the message, holding the conversation "
    "state, deciding when the human takes over, and making sure the result reaches "
    "the user reliably."
)

# ─── CHAPTER 2 — ARCHITECTURE ──────────────────────────────────────────────
doc.h1("2. The big picture")

doc.body(
    "Before we look at any code, picture the system as a chain of components. A "
    "customer's message has to travel through every link in this chain to come "
    "back as an intelligent reply."
)

doc.h2("The components, in order of how a message flows through them")

doc.kv("Customer's phone", "A regular WhatsApp client. The customer doesn't know there is a bot — to them it is just a chat with the agency.")
doc.kv("Twilio", "A telecommunications API. Twilio owns the WhatsApp business number and handles the WhatsApp Business protocol so we don't have to. When a message arrives, Twilio POSTs it to a webhook URL we control.")
doc.kv("Railway (Flask)", "Our backend, written in Python with Flask. Railway hosts it. The webhook lives here. This is the brain of the system.")
doc.kv("Anthropic Claude", "The large language model. We send the conversation history and a system prompt; Claude returns the next reply.")
doc.kv("PostgreSQL", "The database, also hosted on Railway. Stores tenants, conversations, leads, errors, everything.")
doc.kv("Vercel (Next.js)", "The frontend dashboard where the agency owner monitors conversations, edits tenants, and sees their quotes. Hosted on Vercel because Next.js deploys there in one click.")

doc.h2("The path of a single message")
doc.body(
    "A customer types \"Hola\" in WhatsApp.\n\n"
    "(1) WhatsApp delivers the message to Twilio, the carrier we registered.\n\n"
    "(2) Twilio POSTs a form to https://our-app.up.railway.app/whatsapp with "
    "fields like From, To, and Body.\n\n"
    "(3) Flask immediately spawns a background thread to do the slow work, then "
    "returns an empty TwiML response so Twilio doesn't time out and retry.\n\n"
    "(4) The background thread looks up which agency (tenant) owns the To "
    "number, loads any prior conversation history from PostgreSQL, and calls "
    "Anthropic with the full message history plus a system prompt that defines "
    "the bot's personality and goals.\n\n"
    "(5) Claude returns a reply in Spanish. The thread saves the new turn back "
    "to PostgreSQL and sends the reply via the Twilio REST API.\n\n"
    "(6) Twilio delivers the reply to WhatsApp. The customer sees a message "
    "appear, indistinguishable from a human typing on the other side."
)

doc.callout(
    "Lesson 2 — Decoupling",
    "Notice how the slow work (calling Claude) is decoupled from the fast work "
    "(answering Twilio's webhook). This is one of the most important patterns in "
    "any system that calls a slow third-party API. We learned this the hard way: "
    "see Chapter 6, Bug #2."
)

# ─── CHAPTER 3 — TOOL CHOICES ──────────────────────────────────────────────
doc.h1("3. Choosing the tools")

doc.body(
    "Every tool you see in this stack was chosen for a reason. A teacher should "
    "always tell you the why, not just the what. Here are the decisions and the "
    "trade-offs behind each one."
)

doc.h2("Why Anthropic Claude (and not OpenAI's GPT)")
doc.body(
    "Both work. We chose Claude — specifically Sonnet — for three reasons. "
    "First, in our own testing Claude follows long, structured instructions more "
    "reliably than GPT. Our system prompt is more than 200 lines of rules about "
    "tone, when to ask for the customer's name, when to generate JSON, when to "
    "escalate to a human. Models that drift from the prompt break the entire "
    "product. Second, Claude's Spanish output feels more natural — important "
    "because every customer is Mexican. Third, the Anthropic API has a saner "
    "Python SDK with better error messages."
)
doc.body(
    "If you are studying this, the lesson is: pick the model based on your specific "
    "tasks, not on benchmark numbers. Test both, look at real outputs, decide."
)

doc.h2("Why Flask, not Django or FastAPI")
doc.body(
    "Flask is small. The whole backend fits in one file you can read in an "
    "afternoon. Django would have given us an ORM, an admin panel, and an auth "
    "system for free, but most of those features would be either unused or in "
    "conflict with how we want to do things (we wanted multi-tenancy from day "
    "one and Django's defaults assume single-tenant). FastAPI is great for "
    "high-throughput JSON APIs but our app is mostly slow webhook handlers and "
    "form posts, so async wasn't worth the extra mental overhead."
)

doc.h2("Why Next.js for the dashboard")
doc.body(
    "Originally the dashboard was server-rendered HTML templates, written in "
    "Jinja inside Flask. It worked, but as soon as we wanted real interactivity "
    "(modals, animations, polling, optimistic updates), every change required "
    "fighting with vanilla JavaScript. We rebuilt the dashboard in Next.js, "
    "kept the Flask backend as a JSON API, and the dashboard became 5x faster "
    "to evolve. Vercel is the natural deploy target for Next.js — one click."
)

doc.h2("Why PostgreSQL, not SQLite or MongoDB")
doc.body(
    "SQLite is what we started with, because Railway gives you a free volume "
    "and SQLite is zero-setup. The moment we added multi-tenancy and more than "
    "one process needed to write to the database, SQLite became a problem "
    "(its file-locking model doesn't scale). PostgreSQL solved that overnight "
    "and gave us JSONB columns for free, which is how we store conversation "
    "history without designing a separate schema for it. MongoDB would also work "
    "but we already had PostgreSQL and the relational model fits our data."
)

doc.h2("Why Twilio")
doc.body(
    "Because the official WhatsApp Business API is a pain to integrate directly "
    "with Meta. Twilio is a layer on top that gives you a normal REST API and a "
    "webhook, and they handle the Meta paperwork for sender approval. The cost "
    "is per message, which is fine for our scale."
)

doc.h2("Why Railway and Vercel")
doc.body(
    "Both deploy from a Git push. Both give you logs, environment variables, "
    "and a database in the same dashboard. We could have used AWS or GCP, but "
    "those would have added a week of DevOps for a project that has zero need "
    "for that complexity. The lesson here: pick the smallest infrastructure "
    "that works. You can always migrate later. You usually never need to."
)

# ─── CHAPTER 4 — HOW THE AI ACTUALLY WORKS ─────────────────────────────────
doc.h1("4. How the AI actually works")

doc.body(
    "When students hear \"AI agent\" they often imagine something exotic — a "
    "neural network we trained, a complex chain of prompts, an autonomous "
    "decision tree. The reality is much simpler and much more interesting."
)

doc.h2("The whole AI is one function call")
doc.body(
    "The core of our AI is this:"
)

doc.code_block("""
response = anthropic.messages.create(
    model="claude-sonnet-4-6",
    system=SYSTEM_PROMPT,
    messages=conversation_history,
    max_tokens=1024,
)
""")

doc.body(
    "That is it. We send the model two things: a system prompt that tells it "
    "how to behave, and the entire history of the conversation so far. Claude "
    "returns the next message. We append it to the history and save the new "
    "history back to PostgreSQL. The next time the customer sends something, "
    "we load the history, append the new user message, and call again."
)

doc.callout(
    "The model has no memory",
    "This is the most important thing to understand about LLMs: the model itself "
    "has no memory between calls. Every API call is stateless. The illusion of a "
    "continuous conversation is created entirely by us, the application developers, "
    "by re-sending the entire history every single time. The database is the memory."
)

doc.h2("The system prompt is the product")
doc.body(
    "Our system prompt is over 200 lines long. It defines the bot's personality "
    "(\"like a friend who knows a lot about travel, warm but professional\"), "
    "the rules of conversation (\"max 2-3 sentences per message\"), the data we "
    "need to collect (destination, dates, travelers, hotel category), how to handle "
    "tricky situations (\"if the customer is frustrated, acknowledge it first\"), "
    "and a structured output format for when the bot has enough information to "
    "trigger a quote."
)

doc.body(
    "Engineering this prompt is most of the actual work in building an AI "
    "product. It is iterative: you write a version, test it on dozens of real "
    "conversations, find the cases where the bot misbehaves, add a rule, test "
    "again. There is no shortcut and no automatic optimizer for this. It is "
    "design work, like designing a UI."
)

doc.h2("Why we don't fine-tune the model")
doc.body(
    "Fine-tuning means training the model on your own data so it bakes the "
    "behavior into its weights. It is appropriate when you have thousands of "
    "examples of the exact behavior you want, when prompt engineering has hit "
    "its limit, and when you need to reduce token costs at scale. We have none "
    "of those problems. Prompt engineering is faster to iterate, easier to "
    "debug, easier to update when behavior needs to change, and it works "
    "perfectly well for our use case. Most LLM applications you see in the "
    "wild are pure prompt engineering — even at large companies."
)

doc.h2("Structured output: how we know when to act")
doc.body(
    "When the bot has collected all the information it needs, we instruct it "
    "to emit a special marker followed by a JSON block:"
)
doc.code_block("""
###QUOTE_REQUEST###
{
  "destino": "Cancún",
  "fecha_ida": "2026-07-15",
  "fecha_vuelta": "2026-07-20",
  "adultos": 2,
  ...
}
###END_QUOTE###
""")

doc.body(
    "Our backend parses this out of the AI response, saves the structured "
    "data to the database, and shows it to the agent in their dashboard with "
    "all the price fields ready to fill in. The agent fills the prices, the "
    "system formats a beautiful quotation, and sends it back to the customer "
    "via WhatsApp automatically. This pattern — telling the LLM to emit a "
    "structured marker that your code can parse — is the simplest way to "
    "bridge a free-text AI to a structured workflow."
)

# ─── CHAPTER 5 — MULTI TENANCY ─────────────────────────────────────────────
doc.h1("5. Multi-tenancy")

doc.body(
    "Single-tenant means: one app, one customer. Multi-tenant means: one app, "
    "many customers, all sharing the same code and the same database, but each "
    "of them only sees their own data. Almost every real SaaS product is "
    "multi-tenant. It is the difference between a hobby project and a business."
)

doc.h2("How we did it")
doc.body(
    "We added a tenants table to PostgreSQL. Every other table — conversations, "
    "leads, errors — has a tenant_id column that links the row to its owner. "
    "Every database query is filtered by the current logged-in tenant's id, so "
    "agency A literally cannot see agency B's conversations. The Twilio webhook "
    "looks up the tenant by the To phone number (since each agency has its own "
    "WhatsApp number), the dashboard looks up the tenant by the logged-in user's "
    "session."
)

doc.h2("Why it's worth the effort")
doc.body(
    "Without multi-tenancy you would need to deploy a separate copy of the app "
    "for every customer, with a separate database and a separate DNS entry. "
    "Onboarding a new agency would take an engineer half a day. With multi-tenancy "
    "it takes a database insert — a single click in the admin panel. That is the "
    "leverage that turns a project into a product."
)

doc.callout(
    "The trap we fell into",
    "When we migrated from single-tenant to multi-tenant, the old code used to "
    "read the agency's WhatsApp number from an environment variable on every "
    "request. The new code reads it from the tenant's database row. The seed "
    "code that creates the first admin tenant copies the env var into the row "
    "ONCE, at first boot, and then never again. So when we changed the env var "
    "later, the database row stayed stale and the bot started replying from the "
    "wrong number. The lesson: when you migrate from \"config in env vars\" to "
    "\"config in database\", you lose the ability to update config by changing "
    "the env var. Make this explicit in your design."
)

# ─── CHAPTER 6 — REAL BUGS ─────────────────────────────────────────────────
doc.h1("6. Real bugs, real lessons")

doc.body(
    "The most valuable thing in any engineering education is studying real "
    "bugs from real systems. Here are five we hit on this project, what caused "
    "each one, and what to remember next time you write similar code."
)

doc.h2("Bug 1 — None vs missing key")
doc.body(
    "The Monitor page was crashing with AttributeError: 'NoneType' object has "
    "no attribute 'get'. The crashing line looked harmless:"
)
doc.code_block("""
quote_req = convo.get("quote_request", {})
client = quote_req.get("nombre_cliente", "")
""")
doc.body(
    "The fix:"
)
doc.code_block("""
quote_req = convo.get("quote_request") or {}
""")
doc.body(
    "The trap: dict.get(key, default) only returns the default when the key is "
    "MISSING. If the key exists with a value of None, you get None. Our "
    "conversations had quote_request set to None for fresh conversations, so "
    "the second .get crashed. Whenever you see dict.get(\"x\", {}), ask yourself: "
    "could this key exist with a None value? If yes, use `or {}` instead."
)

doc.h2("Bug 2 — The Anthropic call had no timeout")
doc.body(
    "The WhatsApp bot got stuck. Every new message just printed \"calling AI...\" "
    "and never returned. Eventually we discovered two compounding problems:"
)
doc.bullet("The Anthropic SDK's default timeout is ten minutes. A stuck connection blocked our worker for that long.")
doc.bullet("Twilio's webhook timeout is fifteen seconds. After fifteen seconds Twilio gives up and retries the webhook, which queues another message on the same blocked worker.")
doc.bullet("Gunicorn was running with one sync worker. One blocked request blocked the entire app.")
doc.body("We fixed it three ways at once:")
doc.bullet("Set timeout=30s on the Anthropic client. A stuck call now fails fast.")
doc.bullet("Process the AI call in a background thread and return the empty TwiML response immediately. Twilio is happy in milliseconds.")
doc.bullet("The reply goes out via the Twilio REST API from the background thread, decoupled from the webhook acknowledgement.")
doc.body(
    "The general lesson: any time your code calls an external service, give it "
    "an explicit timeout, and decouple the slow work from the request that has "
    "to respond fast. This pattern shows up in every distributed system."
)

doc.h2("Bug 3 — Misleading success log")
doc.body(
    "We were sure the bot was sending replies, because the logs said \"WhatsApp: "
    "sent OK\". The customer never received them. Eventually we realized: our "
    "send function caught any exception silently and printed the success line "
    "afterwards regardless. Twilio was actually rejecting the messages."
)
doc.callout(
    "Lesson",
    "If a function logs \"OK\" without inspecting the actual result of the call "
    "it just made, that log is lying. Either log the real result (status, ID) "
    "or don't log success at all. Logs that lie waste hours of debugging."
)

doc.h2("Bug 4 — The wrong sender number")
doc.body(
    "After Bug 3, with proper logging, we saw the messages were being sent "
    "from the Twilio sandbox sender +14155238886 instead of the agency's real "
    "WhatsApp Business number. Sandbox messages only deliver to phones that "
    "have explicitly joined the sandbox. Why was the wrong number in use? Read "
    "the multi-tenancy callout in Chapter 5: the database row was stale "
    "because the env-var-based seed only ran once. Two bugs that look "
    "unrelated were actually the same root cause expressed in two surfaces."
)

doc.h2("Bug 5 — Brand hardcoded in the prompt")
doc.body(
    "After multi-tenancy, the AI's first reply still introduced itself as "
    "\"Viajes Bumeran Polaris\" even when the tenant's name was something else, "
    "because the brand was hardcoded in the system prompt template. We fixed "
    "it by adding a {{tenant_name}} placeholder and substituting it at request "
    "time. Then we noticed the bot was replying with \"el asistente de Admin\" "
    "because the database column literally said \"Admin\" — the name was set "
    "during seeding from a default env var. We added an edit UI in the admin "
    "panel so any field can be updated without raw SQL."
)

doc.callout(
    "Pattern across all five bugs",
    "Notice how every bug came from a hidden assumption that broke when reality "
    "changed: an empty default vs None, an SDK default timeout, a logging shortcut, "
    "an env-var-to-database migration. Every production system accumulates these "
    "and you fix them as you grow. Reading bug postmortems is the fastest way to "
    "learn how real systems behave under stress."
)

# ─── CHAPTER 7 — STATUS ────────────────────────────────────────────────────
doc.h1("7. Where we are and what is left")

doc.h2("Done")
done = [
    "End-to-end WhatsApp conversation: customer message in, AI reply out, history persisted.",
    "Quote-request extraction with structured JSON markers.",
    "Agent dashboard: monitor, leads, errors, transcripts, manual replies.",
    "Multi-tenant database with tenant-scoped queries.",
    "Email + password authentication with admin role.",
    "Admin panel: create and edit franchises (tenants).",
    "Stripe subscription billing with checkout and webhook.",
    "PDF export of formatted quotations, branded per tenant.",
    "Web chat widget for the agency website (same backend, different channel).",
    "Production deploy on Railway (backend + Postgres) and Vercel (frontend).",
]
for d in done:
    doc.bullet(d)

doc.h2("In progress / pending")
pending = [
    "Archive button for conversations (not hard delete — see decision rationale below).",
    "Dashboard notifications with sound when a quote is ready or a customer asks for a human.",
    "Browser-agent that searches supplier portals (TravelInn) automatically and fills in the prices.",
    "Onboarding flow for new franchises: self-serve signup, Twilio sender request guide, first-conversation walkthrough.",
]
for p in pending:
    doc.bullet(p)

doc.h2("Why archive instead of hard delete")
doc.body(
    "The conversations contain customer data that we may legally need to retain "
    "(Mexican LFPDPPP, dispute receipts, lead funnel metrics). Letting agents "
    "hard-delete records is dangerous: an accidental click can destroy evidence "
    "or break analytics. The pattern most CRMs use, and what we'll adopt, is: "
    "anyone can archive (soft hide), only admins can hard delete via a separate "
    "admin action. No recycle bin yet — that's an over-engineering trap until "
    "we have a real \"agent deleted the wrong thing\" incident to learn from."
)

doc.h2("V2 (next quarter)")
doc.body(
    "The vision for V2 is the browser agent. Right now, after the AI extracts "
    "the customer's request, a human agent has to open the supplier portal "
    "and search for prices. In V2 a separate AI agent will drive the browser "
    "(using a tool like Browser-use or Skyvern), search the portal, parse the "
    "results, and pre-fill the prices in the dashboard. The human agent's only "
    "job becomes a final review and a confirmation. That is the leverage that "
    "lets one franchise owner handle ten times more conversations."
)

# ─── CHAPTER 8 — SKILLS ────────────────────────────────────────────────────
doc.h1("8. Skills checklist for the student")

doc.body(
    "If you want to do this kind of work yourself, here is the path. You don't "
    "need all of these on day one — you need enough to start, and you'll learn "
    "the rest while building."
)

doc.h2("The fundamentals (you need these no matter what you build)")
fundamentals = [
    ("Python", "The language of the backend. Read PEP 8 once, then write code. Learn the standard library before reaching for packages."),
    ("HTTP and REST", "Understand requests, responses, status codes, headers, JSON bodies. Know what a webhook is. This is the language of the web."),
    ("SQL", "Not an ORM — actual SQL. SELECT, JOIN, WHERE, GROUP BY, indexes, transactions. Most production bugs are database bugs."),
    ("Git", "Branches, commits, pull requests, merge vs rebase. Read commit history as a learning tool."),
    ("Linux command line", "ls, cd, grep, ssh, pipes. You'll use this every day forever."),
]
for label, desc in fundamentals:
    doc.kv(label, desc)

doc.h2("The web stack")
web = [
    ("Flask", "Pick a small framework first. Once you can write a Flask app from scratch, switching to Django or FastAPI is easy."),
    ("React + Next.js", "Modern frontend. Learn React first (components, state, props, hooks), then Next.js for routing and deployment."),
    ("TypeScript", "Worth the upfront cost. Catches bugs at compile time and makes refactoring sane."),
    ("PostgreSQL", "Install it locally, write queries against it. Learn JSONB columns — they bridge relational and document worlds."),
]
for label, desc in web:
    doc.kv(label, desc)

doc.h2("The AI layer")
ai = [
    ("LLM API basics", "Read the Anthropic and OpenAI docs end to end. Learn what tokens are, how pricing works, what max_tokens does, what temperature controls."),
    ("Prompt engineering", "There is no substitute for practice. Build small projects, look at the outputs, iterate the prompt. Read other people's published prompts."),
    ("Conversation state", "Understand that the model is stateless and you are in charge of the memory. This is the single most important concept."),
    ("Structured outputs", "Learn how to coax JSON or other structured formats from a free-text model. Tool use / function calling is the next step."),
]
for label, desc in ai:
    doc.kv(label, desc)

doc.h2("Deployment and operations")
ops = [
    ("Railway / Vercel / Render", "Pick one of the no-config platforms first. Don't start with AWS unless you have a specific reason."),
    ("Environment variables", "Learn the difference between secrets (API keys, passwords) and config. Never commit secrets."),
    ("Logs and monitoring", "If your app is in production and you can't read its logs, you are flying blind. Get comfortable reading log streams."),
    ("Reading errors", "Read tracebacks bottom to top. Search for the exact error message before guessing."),
]
for label, desc in ops:
    doc.kv(label, desc)

doc.h2("The mindset")
doc.body(
    "Every engineer you admire has hit every bug in this document at some point "
    "and a thousand more. The difference is that they kept going, kept asking "
    "why, and kept building things that scared them slightly. You don't need to "
    "be a genius to do this work. You need to be patient, curious, and willing "
    "to read the actual error messages instead of skimming them."
)

doc.quote(
    "The only way to learn how a complicated system works is to build a "
    "simpler one and watch it grow."
)

doc.body(
    "This project is exactly that. It started as a single Python file that "
    "answered \"Hola\" with a hardcoded reply. It is now a multi-tenant SaaS "
    "with a payment system, a dashboard, and an AI brain. Every line of it was "
    "written by someone who, at some point in the past, did not know how. You "
    "are not behind. You are exactly where everyone starts. Pick something "
    "small and build it."
)

# ─── BACK COVER ────────────────────────────────────────────────────────────
doc.add_page()
doc.set_fill_color(*PURPLE)
doc.rect(0, 0, doc.w, doc.h, "F")
doc.set_text_color(255, 255, 255)
doc.set_font("Helvetica", "B", 28)
doc.set_xy(20, 100)
doc.cell(0, 14, "Build something")
doc.set_xy(20, 116)
doc.cell(0, 14, "small. Then keep")
doc.set_xy(20, 132)
doc.cell(0, 14, "going.")

doc.set_font("Helvetica", "", 11)
doc.set_xy(20, 160)
doc.cell(0, 6, "Voyage — Travel AI Platform")
doc.set_xy(20, 167)
doc.cell(0, 6, "A teaching guide for AI application development")
doc.set_xy(20, 175)
doc.cell(0, 6, f"Edition: {datetime.now().strftime('%B %Y')}")

doc.output(OUTPUT)
print(f"Wrote {OUTPUT}")
