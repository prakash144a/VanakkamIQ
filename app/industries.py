"""The kinds of business on the website (decided 2026-12-07): tabs on the home page, in step with the example-call
player; /for/<slug> opens the tab.

Each has its own example call (static/site/calls.json, built by scripts/sample_calls.py) and pictures of
the owner dashboard (the first one is shown) (static/site/screens/, made by scripts/site_screens.py from the real dashboard templates
with made-up businesses and customers). Everything said here must be something VanakkamIQ does today.
"""

from dataclasses import dataclass

from app.pricing import PRICING, Bill, monthly_bill


@dataclass(frozen=True)
class Screen:
    key: str  # static/site/screens/<slug>-<key>.webp
    title: str
    text: str
    alt: str


@dataclass(frozen=True)
class Industry:
    slug: str
    name: str  # "Restaurants & food"
    chip: str  # the label above the headline
    title: str
    lead: str
    examples: tuple[str, ...]  # the businesses the page is for
    card: str  # one sentence on the home page
    call: str  # the example call's id in calls.json
    demo_type: str  # preselected "Type of business" in the demo form (site_routes.BUSINESS_TYPES)
    features: tuple[tuple[str, str], ...]
    screens: tuple[Screen, ...]
    team: tuple[str, ...]  # when the AI brings in a person
    typical: tuple[str, int, int]  # (who, calls a month, orders a month) for the pricing example

    def bill(self) -> Bill:
        who, calls, orders = self.typical
        return monthly_bill(calls * PRICING.typical_call_minutes, orders)


INDUSTRIES: tuple[Industry, ...] = (
    Industry(
        slug="restaurants", name="Restaurants & food", chip="For restaurants, cafés and food businesses",
        title="Every order taken, even in the rush.",
        lead=("VanakkamIQ answers your restaurant's phone, takes orders from your menu, answers menu questions in "
              "the caller's language and sends every order straight to your kitchen's orders board."),
        examples=("Restaurants", "Takeout", "Cafés & coffee", "Bakeries & sweet shops", "Pizza", "Food trucks",
                  "Catering", "Tiffin & meal prep"),
        card="Phone orders from your menu, onto a live orders board.",
        call="restaurant", demo_type="restaurant",
        features=(
            ("Orders from your menu", "Sizes, spice levels and add-ons, read back with the total before it's confirmed. Nothing is invented: only what's on your menu."),
            ("A live orders board", "New, preparing, ready: each order with its pickup time, notes and the caller's number, the moment it's confirmed."),
            ("Knows your regulars", "Returning callers are greeted by name and offered their usual, like your best host would."),
            ("Calm in the rush", "Every line answered at once. Busy? Change the ready time or pause orders from the board, and the AI tells callers."),
            ("Menu questions, any language", "Vegetarian dishes, spice, hours, parking, delivery area: answered from your menu and saved answers."),
            ("Pickup and delivery", "Takes the delivery address and phone number, and quotes the ready time you set."),
        ),
        screens=(
            Screen("orders", "Your orders board", "Phone orders land here as they're confirmed. Move them along with one tap.",
                   "The VanakkamIQ orders board for Chennai Spice House, with New, Preparing and Ready columns of phone orders"),
            Screen("call", "Every call, word for word", "The transcript, a short summary and the order it produced.",
                   "A call in the dashboard: the transcript of Dhivya ordering chicken biryani, with the order and its total"),
            Screen("calls", "All your calls at a glance", "Who called, how long, and what came of it.",
                   "The list of recent calls for Chennai Spice House, each with its outcome and summary"),
        ),
        team=("Food allergies or medical diets: it never promises a dish is allergen-free and offers a team member.",
              "Catering and large orders above the limit you set.",
              "Anyone who asks for a person: transferred to your phone, or a call back."),
        typical=("a neighborhood takeout restaurant", 200, 80),
    ),
    Industry(
        slug="stores", name="Shops & grocery", chip="For grocery stores, markets and shops",
        title="\"Do you have it?\" Answered, and kept aside.",
        lead=("VanakkamIQ answers your store's phone, tells callers what you have and what it costs, and takes "
              "orders for pickup or delivery, onto a board your staff packs from."),
        examples=("Indian & ethnic grocers", "Specialty food & halal markets", "Convenience stores", "Florists",
                  "Boutiques & sari shops", "Gift shops", "Hardware stores", "Pet stores"),
        card="Stock and price questions, and orders kept for pickup.",
        call="grocery", demo_type="retail",
        features=(
            ("Stock and prices", "Answers from your product list, including what's out of stock today, so nobody drives over for nothing."),
            ("Orders for pickup or delivery", "Read back with the total, then onto your board: New, Being packed, Ready."),
            ("Your hours and policies", "Opening hours, holiday closures, directions, returns: from your saved answers."),
            ("Any language", "Callers speak Tamil, Hindi, Spanish or English, and VanakkamIQ answers in kind."),
            ("Knows your regulars", "Greets returning customers by name and remembers what they usually order."),
            ("Your staff keep serving", "The person at the counter isn't pulled away by the phone."),
        ),
        screens=(
            Screen("orders", "Orders to pack", "Each phone order with what to pack, the pickup time and the customer's number.",
                   "The orders board for Madurai Fresh Market, with New, Being packed and Ready columns of grocery orders"),
            Screen("call", "Every call, word for word", "The transcript, a short summary and the order.",
                   "A call in the dashboard: Karthik asking about curry leaves and rice, with the pickup order"),
            Screen("callbacks", "Return calls", "When a caller needs a person, they're listed here to call back.",
                   "The Return calls list for Madurai Fresh Market, with callers waiting for a call back"),
        ),
        team=("Returns, exchanges and warranty claims.",
              "Bulk or wholesale orders.",
              "Anyone who asks for a person: transferred to your phone, or a call back."),
        typical=("a neighborhood grocery store", 150, 40),
    ),
    Industry(
        slug="home-services", name="Home services", chip="For plumbers, electricians, HVAC and cleaners",
        title="The after-hours call is the job.",
        lead=("When you're on a job or off for the night, VanakkamIQ answers, finds out what's wrong and where, "
              "and puts it in front of you, so the caller doesn't ring the next number on the list."),
        examples=("Plumbers", "Electricians", "Heating & air conditioning", "House cleaning", "Landscaping",
                  "Pest control", "Handymen", "Movers"),
        card="Every job call answered, with the details you need to call back.",
        call="plumber", demo_type="services",
        features=(
            ("No voicemail, ever", "Nights, weekends, or while your hands are full: every caller gets a person-like answer."),
            ("The job details, collected", "Name, address, what's wrong and the best number, written down for you."),
            ("Urgent calls to your phone", "Turn on transfers and urgent callers are put through to the on-call phone; otherwise they go on your call-back list with every detail."),
            ("Common questions answered", "Service area, hours, what you do and don't do, call-out fees: from your saved answers."),
            ("No guessing", "It never quotes a price or gives safety advice you haven't saved. It takes a message instead."),
            ("Every call summarized", "Read the summary instead of listening to voicemails."),
        ),
        screens=(
            Screen("callbacks", "Your call-back list", "Each caller with their address, the problem and how long they've waited.",
                   "The Return calls list for Evergreen Plumbing, with David's urgent water heater leak at the top"),
            Screen("call", "Every call, word for word", "The transcript and a one-line summary of the job.",
                   "A call in the dashboard: David reporting a leaking water heater, with the call-back request"),
            Screen("calls", "All your calls at a glance", "Who called, when, and what they needed.",
                   "The list of recent calls for Evergreen Plumbing, each with a short summary"),
        ),
        team=("Anything that needs a professional's judgment, including safety questions.",
              "Price quotes that aren't in your saved answers.",
              "Requests to book or change a visit: taken as a message for your team."),
        typical=("a two-van plumbing business", 120, 0),
    ),
    Industry(
        slug="auto", name="Auto repair & car care", chip="For auto repair shops, tires and detailing",
        title="Keep your mechanics under the car, not on the phone.",
        lead=("VanakkamIQ answers your shop's phone, handles the price and hours questions, and turns "
              "\"is my car ready?\" into a call-back list for the right person."),
        examples=("Auto repair", "Tire shops", "Oil change & quick lube", "Body shops", "Detailing", "Car wash",
                  "Towing"),
        card="Price questions answered, status calls turned into a call-back list.",
        call="auto", demo_type="services",
        features=(
            ("Service and price questions", "Oil changes, rotations, inspections, walk-in times: from your saved answers, never made up."),
            ("\"Is my car ready?\"", "It takes the name, the car and the number, for whoever's working on it to call back."),
            ("Towing and breakdowns", "Urgent callers are transferred to your phone when transfers are on."),
            ("Hours and directions", "Opening hours, holiday closures, shuttle or loaner policies, where to park."),
            ("Any language", "Customers explain the problem in the language they're comfortable in."),
            ("Every call summarized", "Skim the day's calls in a minute."),
        ),
        screens=(
            Screen("callbacks", "Your call-back list", "Who's waiting to hear about their car, and how long they've waited.",
                   "The Return calls list for Lakeside Auto Care, with Meera asking about her Camry's brakes"),
            Screen("call", "Every call, word for word", "The transcript and a short summary.",
                   "A call in the dashboard: Meera asking about an oil change and her Camry, with the call-back request"),
            Screen("calls", "All your calls at a glance", "Who called, how long, and what they needed.",
                   "The list of recent calls for Lakeside Auto Care, each with a short summary"),
        ),
        team=("Repair status, estimates and diagnoses: taken as a message for your team.",
              "Price quotes that aren't in your saved answers.",
              "Anyone who asks for a person: transferred to your phone, or a call back."),
        typical=("a three-bay repair shop", 150, 0),
    ),
    Industry(
        slug="offices", name="Offices & professional services", chip="For accountants, law offices, agencies and consultants",
        title="A professional front desk on every call.",
        lead=("VanakkamIQ answers your office line, handles the routine questions, and puts callers through to the "
              "right person or takes a clear message, in your busiest season too."),
        examples=("Accountants & tax preparers", "Law offices", "Insurance agencies", "Real estate offices",
                  "Immigration consultants", "Travel agencies", "Property management"),
        card="Routine questions answered, messages for the right person.",
        call="office", demo_type="services",
        features=(
            ("The right person", "\"Can I talk to Kavya?\" Transferred when transfers are on, or a message for Kavya to call back."),
            ("The routine, handled", "Hours, documents to bring, fees, location and parking: from your saved answers."),
            ("No advice, ever", "It never gives legal, tax or financial advice. It takes a message for a professional."),
            ("Your busiest season", "Every call answered at once, without hiring a temp."),
            ("Any language", "Clients speak the language they're comfortable in."),
            ("Every call summarized", "Read what each caller needed before you call back."),
        ),
        screens=(
            Screen("callbacks", "Messages for your team", "Each caller with who they asked for, what they need and how long they've waited.",
                   "The Return calls list for Iyer and Associates, with Arjun Mehta waiting for Kavya to call back"),
            Screen("call", "Every call, word for word", "The transcript and a short summary.",
                   "A call in the dashboard: Arjun Mehta asking what to bring for his tax return and asking for Kavya"),
            Screen("faqs", "The answers it gives", "The AI answers only from these, your hours and your address. It never guesses.",
                   "The Saved answers page for Iyer and Associates: documents to bring, fees and parking"),
        ),
        team=("Anything that needs professional judgment: legal, tax, financial or medical questions.",
              "Requests to book, change or cancel an appointment: taken as a message.",
              "Anyone who asks for a person: transferred to your phone, or a call back."),
        typical=("a small accounting office", 100, 0),
    ),
    Industry(
        slug="venues", name="Venues & places of worship", chip="For banquet halls, event venues, temples and hotels",
        title="Every event inquiry, answered and written down.",
        lead=("VanakkamIQ answers questions about your hall, your services and your timings, and takes down every "
              "booking inquiry with the date and guest count for your team."),
        examples=("Banquet halls", "Event venues", "Temples, churches & mosques", "Community centers",
                  "Hotels & motels", "Wedding services"),
        card="Event questions answered, booking inquiries taken down.",
        call="venue", demo_type="other",
        features=(
            ("Event questions", "Capacity, parking, catering and decoration policies: from your saved answers."),
            ("Inquiries, written down", "The date, the guest count, the kind of event and the caller's number, for your events team."),
            ("Timings and schedules", "For temples and community centers: service times, festival days and directions."),
            ("Any language", "Families plan in the language they're comfortable in."),
            ("Every call answered", "Evenings and weekends, when people plan their events."),
            ("Every call summarized", "Read what each caller wanted before you call back."),
        ),
        screens=(
            Screen("callbacks", "Booking inquiries", "Each inquiry with the date, the guest count and the caller's number.",
                   "The Return calls list for Lotus Banquet Hall, with Revathi's engagement inquiry for March 14"),
            Screen("call", "Every call, word for word", "The transcript and a short summary.",
                   "A call in the dashboard: Revathi asking whether the hall fits 150 guests and is free on March 14"),
            Screen("faqs", "The answers it gives", "The AI answers only from these, your hours and your address. It never guesses.",
                   "The Saved answers page for Lotus Banquet Hall: capacity, parking, catering and decorations"),
        ),
        team=("Availability and prices that aren't in your saved answers: taken down for your team.",
              "Requests to book, change or cancel: taken as a message.",
              "Anyone who asks for a person: transferred to your phone, or a call back."),
        typical=("a banquet hall", 80, 0),
    ),
)

BY_SLUG = {i.slug: i for i in INDUSTRIES}
