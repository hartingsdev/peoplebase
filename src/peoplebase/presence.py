"""Where a contact shows up: on the devices, and in the birthday calendar.

The choice of a contact wins over the rules of the settings. Archived contacts are on no device.
"""

from .i18n import q, t

# What can be chosen per contact. Nothing: the rules of the settings decide.
CHOICES = {"": q("As the settings say"), "always": q("Always"), "never": q("Never")}
# Rules of the settings. Of the chosen ones a contact has to fit one, and every condition. Without any all go.
RULES = {
    "phone": q("Has a phone number"),
    "email": q("Has an email address"),
    "address": q("Has a postal address"),
    "birthday": q("Has a birthday"),
    "circle": q("Is in a circle"),
    "alive": q("Is not deceased"),
}
# Not one of several ways in: these have to hold.
CONDITIONS = ("alive",)
# Besides these, every single circle can be chosen, as one more way in.
CIRCLE = "circle:"
_WORDS = {
    "phone": q("with a phone number"),
    "email": q("with an email address"),
    "address": q("with a postal address"),
    "birthday": q("with a birthday"),
    "circle": q("in a circle"),
}
_FIELDS = {"phone": "phones", "email": "emails", "address": "addresses", "circle": "circles"}


def chosen_circles(rules) -> list[str]:
    return [rule.removeprefix(CIRCLE) for rule in rules if rule.startswith(CIRCLE)]


def in_words(rules) -> str:
    """Whom these rules mean, as one sentence."""
    ways = [t(words) for rule, words in _WORDS.items() if rule in rules]
    ways += [t("in the circle “{name}”", name=name) for name in chosen_circles(rules)]
    living = "alive" in rules
    if not ways:
        return t("Chosen: all living contacts.") if living else t("Chosen: all contacts.")
    listed = ways[-1]
    if ways[:-1]:
        listed = t("{some} or {last}", some=", ".join(ways[:-1]), last=listed)
    if living:
        return t("Chosen: living contacts {ways}.", ways=listed)
    return t("Chosen: contacts {ways}.", ways=listed)


def matches(card: dict, extras: dict, rule: str) -> bool:
    if rule.startswith(CIRCLE):
        return rule.removeprefix(CIRCLE) in card["circles"]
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
    ways = [rule for rule in rules if rule not in CONDITIONS]
    fits = not ways or any(matches(values, extras, rule) for rule in ways)
    holds = all(matches(values, extras, rule) for rule in rules if rule in CONDITIONS)
    return "" if fits and holds else "rules"


def in_calendar(extras: dict) -> bool:
    return not (extras["archived"] or extras["no_birthday_event"])
