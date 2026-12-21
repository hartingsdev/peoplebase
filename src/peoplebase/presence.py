"""Where a contact shows up: on the devices, and in the birthday calendar.

The choice of a contact wins over the rules of the settings. Archived contacts are on no device.
"""

from .i18n import q

# What can be chosen per contact. Nothing: the rules of the settings decide.
CHOICES = {"": q("As the settings say"), "always": q("Always"), "never": q("Never")}
# Rules of the settings. A contact goes to the devices if one of the chosen ones fits, without any all do.
RULES = {
    "phone": q("Has a phone number"),
    "email": q("Has an email address"),
    "address": q("Has a postal address"),
    "birthday": q("Has a birthday"),
    "circle": q("Is in a circle"),
    "alive": q("Is not deceased"),
}
_FIELDS = {"phone": "phones", "email": "emails", "address": "addresses", "circle": "circles"}


def matches(card: dict, extras: dict, rule: str) -> bool:
    if rule == "alive":
        return not extras["deceased"]
    if rule == "birthday":
        return bool(card["birthday"] or extras["born"])
    return bool(card[_FIELDS[rule]])


def off_devices(card, extras: dict, rules: tuple[str, ...]) -> str:
    """Why this contact isn't on the devices: archived, never or rules. Empty if it is.

    `card` is a function that reads the card, only needed if rules decide."""
    if extras["archived"]:
        return "archived"
    if extras["on_devices"]:
        return "never" if extras["on_devices"] == "never" else ""
    if not rules:
        return ""
    values = card()
    return "" if any(matches(values, extras, rule) for rule in rules) else "rules"


def in_calendar(extras: dict) -> bool:
    return not (extras["archived"] or extras["no_birthday_event"])
