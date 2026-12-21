# Trial with eM Client and DAVx5

With made-up contacts, before the move. Both devices are connected with an app password of their own. Sync both devices after every step.

On Android: DAVx5 needs the permission for the local network when the server is in the home network (Android 17). Google Calendar shows a new account only after it has been switched on under Settings → Manage accounts.

| No. | Step | Expected on both devices | eM Client | DAVx5 |
|---|---|---|---|---|
| 1 | Create a contact with a birthday on the phone | The contact and exactly one birthday | | |
| 2 | Save the same contact ten times | Still exactly one birthday | | |
| 3 | Change the birthday in eM Client | One event on the new day, not one day off | | |
| 4 | Remove the birthday | Event gone | passed, 20 Dec 2026 | |
| 5 | Change the phone number on the phone | No second contact | | passed, 20 Dec 2026: number, birthday and circle changed on the phone, nothing else |
| 6 | Delete the last phone number in eM Client | Number gone | | |
| 7 | Two numbers with custom labels, then change their order | Labels stay with the right number | | |
| 8 | Delete one of three contacts | Exactly this one gone | passed, 20 Dec 2026, also bringing it back from the history | |
| 9 | Both offline, change the same contact differently, then sync | Nothing is lost silently, both versions are in the history or get reported | passed, 21 Dec 2026: different fields are joined, the same field becomes a conflict to choose in the browser | passed, 21 Dec 2026: the same |
| 10 | Birthday on 29 February | Appears on 28 February in 2027 | | |
| 11 | Birthday without a year on the phone | Appears without a year. What does eM Client show on the contact? | | |
| 12 | Change an event in the birthday calendar | Is rejected or reset | | |
| 13 | Set a photo in eM Client | Appears on the phone and in the browser | | |
| 14 | Assign a circle in the browser, change the category in eM Client | The category appears and changes on both sides | category from eM Client arrives, passed | |
| 15 | Enter a website and Signal in the browser, then change something else on the contact in eM Client | Both contact methods are still there | | |
| 16 | In DAVx5, set the group method to "Groups are per-contact categories" before the first sync, then edit a contact with circles on the phone | The circles are still there | | passed, 20 Dec 2026 |
| 17 | Change only the number of a contact with everything filled in on the phone, then look at it in eM Client | Only what DAVx5 can't keep is gone: `SORT-STRING`, unusual number types like the one of the assistant, a second line of job or nickname | | |
| 18 | Calendar reminders: in the settings choose "On the day" and "1 day before". Create a contact whose birthday is tomorrow, and one whose birthday is the day after. Sync, and leave both apps running past 9 in the morning | For the first one a notification today at 9 (1 day before) and tomorrow at 9, for the second one tomorrow at 9. In DAVx5 the calendar app announces it, not DAVx5: note which one | | |
| 19 | Switch all reminders off in the settings, sync, open one of these events | No reminder on the event, and no second event | | |
| 20 | In the browser add an event "Wedding" for two people with "Every year", dated tomorrow some years ago | Exactly one event "Wedding: … and … (year)" tomorrow, with the same reminders as a birthday | | |
| 21 | Change its title, then remove it, then undo that in the history | The same event changes, disappears and comes back, never two | | |
| 22 | Mark somebody as deceased with today's date of death and "Remember this day every year" | "Anniversary of death: …" today, without a reminder | | |
| 23 | Choose "Never" for a contact in the browser, then "As the settings say" again | It disappears, then it is back with everything, only once | | |
| 24 | Archive a contact with a birthday, then bring it back | Contact and birthday disappear and return | | |
| 25 | Switch a contact to "Not in the birthday calendar" | The birthday disappears, the contact stays | | |
| 26 | In the settings choose "Has a phone number", later remove the rule | Contacts without a number disappear and return, no duplicates | | |
| 27 | With that rule, create a contact without a number on the phone | It stays on the phone | | |
| 28 | With the device offline, change a contact, hide it in the browser, then sync | The device drops it, the browser offers the change as a conflict | | |
