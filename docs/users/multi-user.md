# Several people at once

Everybody on the Wi-Fi of the machine may open MeteorLink Campaign, at the same time, from their own browser: a
laptop, a tablet, a phone. (The MeteorLink Catalog has accounts and roles of its own: [Roles](catalog/roles.md).)

## Operators and observers

| Role | May |
|---|---|
| **observer** | look at everything but change nothing: Monitor, Viewer, logs, clips, downloads, and the state of the machine |
| **operator** | everything: start and stop a night, change the settings, save labels |

Everybody who opens the page is an observer. To act:

1. Click the role button in the header: it reads *observer*. In its bubble, click **Log in as operator…**.
2. Give the **operator password** and a **name**, then log in.
3. The button now reads your name. Click it to find *Log out*, which makes you an observer again.

The name signs your labels, so two operators cannot have the same one at the same time. A name stays taken for
2 minutes after its operator leaves.

The same button shows how many people are connected; its bubble names the operators.

| An observer | |
|---|---|
| **Start** tab | does not see it |
| **Machine** tab | sees the state of the machine (checks, disks, processor, clock, network, configuration), without its settings |
| a button that changes something | is most often dimmed; a click offers to log in, and nothing is changed |

All of it comes back as soon as the observer logs in.

### The password

As long as no password is defined, **everybody can do everything**: the role button reads *open*. The first password is
set on the machine, so that nobody on the Wi-Fi can lock the others out. In the folder of MeteorLink, over SSH for
example:

```bash
python3 campaign.py set-operator-password
```

The password has 4 to 128 characters. It takes effect at once, without a restart. From then on you are an observer too:
click *observer* in the header and log in before you prepare or start a night. The same command with an empty password
goes back to the open mode.

Afterwards, an operator may change or remove the password from the page (role button, **Change password…**, **Remove
password…**).

| When | What happens |
|---|---|
| the password is changed | the other operators log in again, with the new one |
| the dashboard restarts | the operators log in again |
| an operator is not seen for a day | that operator logs in again |
| five wrong passwords in a minute | wait a minute |

!!! warning "It protects from a wrong click, not from an attacker"
    The page is not encrypted: anyone who listens to the Wi-Fi could read the password. Do not reuse one of yours.

## Looking together during a night

Many people may watch the same night. During a night, the images and the videos they ask for are made at a low
priority, a few at a time (one on a machine with four cores): with many people the images of each come more slowly,
and the recording does not wait for them.

Each person chooses how fast their own page is refreshed (⚙ → *Refresh every*, and the **refresh** of the Viewer). A
fast live view is work for the machine: on a small one, keep the [live view](campaign/watch.md#see-the-sky-live) at
one image per second unless you need more.

## Labelling a night together

Two people may label the same night, each on their own screen. A label saved by one appears on the screen of the other
at the next refresh of that page: within about 5 seconds, with the refresh of ⚙ left as it is.

| Good to know | |
|---|---|
| Two people save at the same moment | both changes are kept |
| Two people edit **the same label** | the last one saved wins; the version before stays in the history |
| ++ctrl+z++ | undoes your own changes only, and is refused if somebody changed the labels since |
| Who did what | each label says who made it and who changed it last; the history keeps every change. Without a password (*open*), give your name in the role bubble: otherwise your labels are not signed |

The simplest way to share the work is to take a part of the night each.

!!! danger "One machine per night folder"
    Two machines that write the labels of the same folder, on a shared network disk, are not supported.

How the labels are saved, and the sessions of the operators:
[Inside Campaign](../dev/campaign-internals.md#labels-saved-by-several-people).
