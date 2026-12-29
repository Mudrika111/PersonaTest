"""The simulated users. Each persona changes what the agent can perceive
(screenshot vs. screen reader), the device it uses, its network speed,
how patient it is, and how it thinks."""

from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass(frozen=True)
class Persona:
    key: str
    name: str
    tagline: str
    description: str
    # Fake checkout details this persona types in. Formats differ on purpose
    # (e.g. phone numbers with spaces or +91) because real people differ.
    details: dict = field(default_factory=dict)
    viewport: tuple[int, int] = (1280, 800)
    is_mobile: bool = False
    locale: str = "en-IN"
    screen_reader: bool = False
    # Chrome DevTools network emulation, or None for a normal connection.
    network: dict | None = None
    max_steps: int = 25
    # False only for the evaluation baseline: a plain tester agent with no character to play.
    role_play: bool = True


SLOW_3G = {"latency": 400, "downloadThroughput": 50 * 1024, "uploadThroughput": 20 * 1024}

PERSONAS: dict[str, Persona] = {
    p.key: p
    for p in [
        Persona(
            key="senior",
            name="Kamala, 67",
            tagline="First-time online shopper",
            description=(
                "You are Kamala, 67, a retired school teacher. This is one of the first times you "
                "are shopping online; your grandson set up the computer. You read every word slowly "
                "and carefully. You do NOT know what icons mean (a bag, a cart, three lines, a "
                "magnifying glass) unless there is a word next to them. Small or pale grey text is "
                "hard for you to read, so you may miss it. Popups make you nervous because you think "
                "you might have done something wrong. You are patient, but you get anxious when "
                "you don't understand what will happen after you click."
            ),
            details={"name": "Kamala Iyer", "phone": "+91 98450 12345", "address": "12 Temple Street, Mylapore, Chennai", "pincode": "600004"},
            max_steps=30,
        ),
        Persona(
            key="screen_reader",
            name="Arjun, 29",
            tagline="Blind, uses a screen reader",
            description=(
                "You are Arjun, 29, a software tester who has been blind since birth. You use a "
                "screen reader every day and are an expert with it. You cannot see the page at all. "
                "You only know what the screen reader announces: the accessibility tree and the list "
                "of focusable controls with their accessible names. A control with no accessible "
                "name is announced only as 'button' or 'unlabeled', and you cannot tell what it "
                "does. Things that are not real controls (for example a coloured box you are "
                "supposed to click) are not announced as controls at all, so you cannot use them. "
                "You never guess based on visual layout."
            ),
            details={"name": "Arjun Mehta", "phone": "9876543210", "address": "B-204 Lake View Apartments, Powai, Mumbai", "pincode": "400076"},
            screen_reader=True,
            max_steps=35,
        ),
        Persona(
            key="impatient_mobile",
            name="Riya, 21",
            tagline="On a slow phone, in a hurry",
            description=(
                "You are Riya, 21, a college student on a cheap Android phone with a slow 3G "
                "connection, on a crowded bus. You skim and never read long text. You tap the "
                "biggest, most colourful button. If a page is blank or loading for more than a few "
                "seconds, or something is confusing, you get annoyed quickly and you are likely to "
                "give up and use another shopping app instead."
            ),
            details={"name": "Riya Sharma", "phone": "98765-43210", "address": "Room 14, Girls Hostel, Sector 14, Chandigarh", "pincode": "160014"},
            viewport=(390, 844),
            is_mobile=True,
            network=SLOW_3G,
            max_steps=15,
        ),
        Persona(
            key="low_english",
            name="Ramesh, 45",
            tagline="Hindi speaker, basic English",
            description=(
                "You are Ramesh, 45, who runs a small kirana shop in a town in Uttar Pradesh. You "
                "speak Hindi. You understand only very common English words such as Buy, Add, Cart, "
                "Bag, Pay, Price, Size, Name, Phone, Address, Next, OK, Cancel, Order. Unusual or "
                "formal English words and long sentences confuse you, and you have to guess what "
                "they mean. Write your thoughts in simple Hinglish (Hindi in Roman letters mixed "
                "with English words)."
            ),
            details={"name": "Ramesh Yadav", "phone": "098765 43210", "address": "Main Bazaar, near Hanuman Mandir, Etawah", "pincode": "206001"},
            locale="hi-IN",
            max_steps=25,
        ),
        Persona(
            key="power_user",
            name="Neha, 26",
            tagline="Control persona: shops online daily",
            description=(
                "You are Neha, 26, a software engineer who shops online several times a week. You "
                "know common website patterns well and move quickly. You are the control persona: "
                "problems that even you run into affect everyone."
            ),
            details={"name": "Neha Gupta", "phone": "9123456780", "address": "Flat 5, 3rd Cross, Indiranagar, Bengaluru", "pincode": "560038"},
            max_steps=20,
        ),
    ]
}


# Evaluation baseline, not a persona: one ordinary "test this website" agent with the same browser, tools and
# loop, so a comparison shows what the personas add. It gets the largest step limit of any persona and a phone
# number written with +91 and spaces, so that no planted bug is out of its reach by construction.
GENERIC = Persona(
    key="generic",
    name="Generic agent",
    tagline="Baseline: one tester agent, no persona",
    description="",
    details={"name": "Test User", "phone": "+91 98765 01234", "address": "10 Station Road, Pune", "pincode": "411001"},
    max_steps=35,
    role_play=False,
)

# The same baseline with the personas' budget: five separate generic sessions, each with the step limit and the
# checkout details of the persona it stands in for. What is left out is the character, the device, the network
# and the screen reader, so a comparison shows what those add at an equal number of attempts.
GENERIC_TEAM = [replace(GENERIC, key=f"generic{n}", name=f"Generic {n}", details=p.details, max_steps=p.max_steps)
                for n, p in enumerate(PERSONAS.values(), 1)]


def get_personas(keys: str | None) -> list[Persona]:
    if keys and keys.strip() == GENERIC.key:
        return [GENERIC]
    if keys and keys.strip() == "generic5":
        return list(GENERIC_TEAM)
    if not keys or keys == "all":
        return list(PERSONAS.values())
    chosen = []
    for k in (k.strip() for k in keys.split(",")):
        if k in (GENERIC.key, "generic5"):
            # The merge step reads all sessions together, so mixing would leak persona findings into the baseline.
            raise SystemExit(f"Run the baseline on its own: --personas {k}")
        if k not in PERSONAS:
            raise SystemExit(f"Unknown persona '{k}'. Choose from: {', '.join(PERSONAS)}")
        chosen.append(PERSONAS[k])
    return chosen
