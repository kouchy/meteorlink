# Several people at once

Everybody on the Wi-Fi of the machine may open MeteorLink Campaign, at the same time, from their own browser. (The
MeteorLink Catalog has accounts and roles of its own: [Roles](catalog/roles.md).)

## Operators and observers

| Role | May |
|---|---|
| **observer** | look at everything but modify nothing: Monitor, Viewer, logs, clips, downloads, and the state of the machine |
| **operator** | everything: start and stop a night, change the settings, save labels |

Everybody who opens the page is an observer. To act, click the role button in the header, then give the **operator
password** and a **name**. The name signs your labels, so two operators cannot have the same one. *Log out*, in the
same bubble, makes you an observer again.

The header also shows how many people are connected; its bubble names the operators.

An observer does not see the **Start** tab, and the **Machine** tab shows him the state of the machine (checks, disks,
processor, clock, network, configuration) without its settings. Both come back as soon as he logs in.

### The password

As long as no password is defined, **everybody can do everything**: the role button says `open`. The first password is
set on the machine, so that nobody on the Wi-Fi can lock the others out:

```bash
python3 campaign.py set-operator-password
```

It takes effect at once, without a restart. An empty password goes back to the open mode. Afterwards, an operator may
change it from the page.

- After a restart of the dashboard, operators log in again.
- After five wrong passwords, wait a minute.

!!! warning "It protects from a wrong click, not from an attacker"
    The page is not encrypted: anyone who listens to the Wi-Fi could read the password. Do not reuse one of yours.

## Labelling a night together

Two people may label the same night, each on their own screen. A label saved by one appears on the screen of the other
within about 5 seconds.

| Good to know | |
|---|---|
| Two people save at the same moment | both changes are kept |
| Two people edit **the same label** | the last one saved wins; the version before stays in the history |
| ++ctrl+z++ | undoes your own changes only, and is refused if somebody changed the labels since |
| Who did what | each label says who made it and who changed it last; the history keeps every change |

The simplest way to share the work is to take a part of the night each.

!!! danger "One machine per night folder"
    Two machines that write the labels of the same folder, on a shared network disk, are not supported.

How the labels are saved, and the sessions of the operators:
[Inside Campaign](../dev/campaign-internals.md#labels-saved-by-several-people).
