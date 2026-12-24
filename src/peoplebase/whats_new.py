"""What the page “What’s new” tells the people who use the app, written by hand in plain words.

Add the notes of a version before its release branch is created, the newest version first:
`scripts/release.py` refuses a version without them. It reads this file without running it, so `NOTES`
stays a plain tuple.
"""

from .i18n import q

NOTES = (
    (
        "1.3.0",
        (
            q(
                "Report a bug or an idea with “Feedback” in the menu, on a phone under “Settings”. It becomes public on GitHub, and you see beforehand exactly what will be there."
            ),
        ),
    ),
    (
        "1.2.2",
        (
            q(
                "What changed on your phone meanwhile now also appears when you come back while the network is being prepared."
            ),
        ),
    ),
    (
        "1.2.1",
        (
            q(
                "After saving the details of a person, the message is read out and the keyboard goes on from there."
            ),
            q(
                "On a large screen, the network is prepared while you are on another page, so that it is there sooner."
            ),
        ),
    ),
    (
        "1.2.0",
        (
            q(
                "Keyboard and screen reader: after saving on a person’s page you stay where you were, and the suggestions for a person are read out."
            ),
            q("The network of a large address book appears faster."),
            q("Dismissing a birthday reminder on a device no longer shows a sync error."),
            q("Add somebody new right where you add a relationship: type the name."),
            q("“Save photo” no longer stays open for seconds on a busy device."),
        ),
    ),
    (
        "1.1.1",
        (q("“About and licences” has a way back, and the settings no longer scroll into empty space."),),
    ),
    (
        "1.1.0",
        (
            q("A new calendar page shows the birthdays of a month or of a whole year."),
            q("Promises: write down what you said you would do, with a date if you like, and tick it off."),
            q(
                "A person’s page now has facts and interests. Click an interest to see everyone who shares it."
            ),
            q(
                "An event, such as a wedding, can come round every year. You can also choose to remember the day somebody died."
            ),
            q(
                "The birthday calendar on your devices can remind you in advance. Choose when in the settings."
            ),
            q("A person’s page shows your last contact, and the list of people can be sorted by it."),
            q(
                "More kinds of relationships, such as engaged, neighbour, landlord or your own words. You can change the kind later, or say that somebody needs none."
            ),
            q(
                "A click on a phone number, email address or postal address now calls, writes or opens the map. To change a value, use “Edit”."
            ),
            q(
                "The network opens as a drawing. You can switch lines off, see a card when you point at someone, and zoom with a slider."
            ),
            q(
                "Crop a photo when you add it, or drag or paste it into the window. Earlier photos are no longer kept, so undoing doesn’t bring one back."
            ),
            q(
                "Choose who goes to your phone and computer, and archive contacts you no longer need in your lists."
            ),
            q("Choose light or dark under “Settings”, or follow your device. The network is light now, too."),
            q("The network appears much faster, and you can go elsewhere while it is still being drawn."),
            q("Choose the country of an address from a list."),
            q("To delete or archive a contact, open “Edit”. The buttons are at the end."),
            q(
                "New pages under “Settings”: “About and licences” with the version you are using, and this one."
            ),
        ),
    ),
)
