# WYD design

The settled look of the app, and the screens to build from. **Status (2026-12-29): every F1 screen is approved and exported** to [screens/](screens/), and the values are in [tokens.md](tokens.md). The chat screens are approved as a direction; their details come with M3.

- **Working canvas:** [WYD visual directions](https://claude.ai/artifact/BidSy2Vgiju21o6ccW2TN1) (private). One canvas page per area; "Round 1" holds the three first directions.
- **This folder:** only what's been approved, so the code always has one fixed version to match.

## How a design gets here

1. Claude draws it on the canvas.
2. The user comments, changes and approves it.
3. Claude exports the approved screen into `screens/` and records the decision below.
4. A later change goes through the canvas again, then updates the file here.

```
design/
├── README.md      this file: brief, rules, decisions
├── tokens.md      colours, type, spacing, motion
└── screens/       one folder per screen: desktop, phone, and its states (WebP, twice the size)
```

**Read the pictures with this in mind:**
- They show the finished app. **F1 has no chat**, so it leaves out the chats icon in the navbar, the *Messages* button and *Say hi*. Everything in `screens/chat-m3/` belongs to M3, groups to M4.
- The picture in the first post belongs to M4.
- Names, posts and numbers are made up.
- Where a picture and [tokens.md](tokens.md) disagree, the tokens win.

## Brief

WYD ("what you doing?") is a small social app that grows into a chat app. It should feel like the people in it, not like a company tool.

**What the design has to work with** (from the API as it is today):

- **No images until M4.** Until then a person is an initial, a display name, an `@username`, pronouns and one accent colour. The design must look finished without photos, and have room for avatars, banners and post images later.
- **Accent colours are free.** Any `#RRGGBB`, or none. Text on or in that colour must stay readable in both themes.
- **Light, dark and system themes.** All three are user settings.
- **Short posts:** 1–256 characters, with a like count. No comments, reposts or follower counts.
- **Names can be long:** display names up to 64 characters, usernames 5–64, pronouns 16, bios 128 with line breaks.
- **Chat is the future centre.** The layout needs a place for it from the start.

## Direction (chosen 2026-12-29)

**A conventional, open feed. The personality lives in the chats.** The first round was too far from what people expect of a feed.

- **Feed:** one centred column, posts separated by space, with no boxes or divider lines. Infinite scroll, newest first. The post form sits at the top and **grows with the text**, so people see everything they've written (up to half the screen height, then it scrolls). Posts keep their line breaks.
- **Avatars and banners:** every post and person has a round avatar slot, and the profile preview has a banner. Until M4 both show the person's accent colour (and their initial).
- **"Just posted"** next to the feed: people who posted recently. It stays in place while the posts scroll. Clicking one opens a small profile preview. On a phone it's a row above the posts, and there it scrolls away with them.
- **Far down the feed** (once the post form is off screen), two buttons join the navbar: *back to top* and *new post*. New post opens the form in a slightly transparent box over the feed. The unfinished text is shared with the form at the top, and closing the box keeps it. After posting, a short message offers to show the post, so nobody loses their place.
- **Navbar:** a small floating bar with feed, search, chats, settings and profile. No sidebar. **At the top on desktop, at the bottom on a phone.** Icons without a word show it on hover and on keyboard focus.
- **Messages corner** (from M3): a button at the bottom right that lists recent chats. Not on phones, where the navbar leads to the chats.
- **Small chat windows** (from M3): several chats can stay open next to the feed.
  - **One open chat changes nothing else on the page.** With two or more, the feed moves aside to stay readable and "Just posted" sits above the windows, still as the plain list. A profile preview opens only when someone clicks a person.
  - **Everything glides to its new place** (under half a second) instead of jumping, and a new window fades in. With `prefers-reduced-motion` it changes at once.
  - As many windows show as fit (two at 1280 px, three at most). The rest, and minimised ones, become small building tiles above the messages button.
  - *Expand* opens that conversation on the chats page and closes its small window. The other windows are still there on the way back.
- **Hover:** a soft background on anything clickable, avatars grow slightly, and the heart grows. Hover never holds information that a touch screen can't reach.
- **Lit windows** (from M3, groups in M4): each chat is a building, and a person's window is lit in their accent colour if they sent a message in that chat within the last few minutes (10 in the sketch). It doesn't scale to a public feed with many users, so it's only used in chats.
- **Chats page** (from M3): the page itself never scrolls. The messages scroll inside it, the message field is always visible, and scrolling up loads older messages without moving what you're reading. *Newest messages* leads back down.
  - Both side panels slide, by dragging or clicking their handle. The panel follows the pointer and snaps to open or closed on release. Only the area around the visible handle reacts (28 × 88 px), not the whole edge, so it never catches a click meant for the chat: the chat list shrinks to its building tiles, the lit windows hide completely. On a narrow window only one is open at a time. On a phone the list is always tiles and the lit windows are hidden.
- **Login and register** show a night street whose windows slowly switch on and off. After a login a window lights up in the person's **accent colour**, with an arrow and "you", and then the feed opens. After registering it lights up in a neutral warm colour, because a new account has no accent colour yet and still has to log in.
- **Profile:** the person stays on the left while their posts scroll on the right. *Say hi* (from M3) opens a small chat window with them; on a phone it opens the chats page.
- **Settings:** a menu at the side, one section at a time: *Profile* (with a live "How others see you" card), *Look*, *Privacy*, *Account*, *Devices*, and *Log out*. New settings get a section, not a longer page. On a phone the menu is the first screen and a section opens over it with a way back.
  - Profile and *Who can read your posts* have a save button and an undo. Before saving, the page says in one sentence what the new visibility will do. Only the theme changes right away: it affects nobody else and shows its own result.
  - Unsaved changes survive switching sections, and the menu marks that section "Not saved". "Logged-in people" says that anyone can make an account.
- **Search:** its own page behind the magnifier in the navbar. It finds **people** by display name or `@username`, from two characters on, ignoring accents and case. Before typing it lists who just posted. Every result shows the `@username`, because display names can be imitated. Signed-out visitors don't get search.
- **New chat** (M3): the plus above the chat list opens the same finder where the conversation normally is, so it also works on a phone, where the list is only tiles. Picking someone you already chat with opens that chat. A new chat exists only once the first message is sent; leaving before that leaves nothing behind.
- **Signed-out feed:** the same feed, with *Log in* and *Create an account* in the navbar and a short intro where the post form would be. Pressing the heart asks to log in.
- **Full-page problems** (not found, offline, too many requests, server error) use the building from the chats. Not found says "or you can't see it", because the API answers `404` for blocked profiles too. Too many requests counts down the wait from `Retry-After`. If the feed is already loaded when the connection drops, it stays and shows a small notice.

**Open:**
- How long the "you" moment may hold up the feed. The sketch waits 1.9 seconds; the feed should load during that time.
- The exact "recently active" time. Decide it with M3.

## Rules

- **Every screen has four states:** loading, empty, error and full.
- **Desktop and phone** are both designed, not derived.
- **Contrast** of at least 4.5:1 for text, 3:1 for large text and controls.
- **Touch targets** of at least 44 px.
- **Motion has a job:** it shows what changed or where something went. Nothing essential is only visible through motion, and everything has a still version for `prefers-reduced-motion`.
- **The living background** never sits behind text without a solid surface in between.

## Screens for F1

| Screen | Status | Pictures |
|---|---|---|
| Feed, signed in | approved 2026-12-29, with loading, empty, error and offline | [feed](screens/feed/) |
| Feed, signed out | approved 2026-12-29: desktop, phone | [signed-out](screens/signed-out/) |
| People search | approved 2026-12-29: nothing typed, results, no match, failed, too many requests | [search](screens/search/) |
| Register, login | approved 2026-12-29: desktop, phone, every error the API gives, the "you" window | [auth](screens/auth/) |
| Post: create, edit, delete | approved 2026-12-29: create in the feed, edit and delete on your own profile | [feed](screens/feed/), [profile](screens/profile/) |
| Profile: own, someone else's | approved 2026-12-29: desktop, phone, loading, no posts, blocked with Undo | [profile](screens/profile/) |
| Settings: profile, account, sessions | approved 2026-12-29: every section, side menu, phone, loading, error | [settings](screens/settings/) |
| App layout with a place for chat | approved with the feed; the look of the chat page is approved too, with *new chat* and *Say hi*; the details come with M3 | [chat-m3](screens/chat-m3/) |
| Not found, offline, too many requests, server error | approved 2026-12-29: desktop; phone for not found | [problems](screens/problems/) |

## Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-29 | Design only the F1 screens now, plus a place for chat in the layout | Group chat and image screens would change before M4 |
| 2026-12-29 | Approved designs live in the repo, exploration stays on the canvas | The code needs one fixed version to match |
| 2026-12-29 | Conventional open feed, not one of the three first directions | They felt too unusual for a main feed. Wanted: a familiar layout with a lot of free space, and no boxed-in column |
| 2026-12-29 | Lit windows move from the feed to the chats | With many users a window per person means nothing; in a chat it shows who's around |
| 2026-12-29 | Floating navbar instead of a sidebar | Keeps the space around the feed free |
| 2026-12-29 | Navbar at the top on desktop, at the bottom on phones | At the bottom of a big screen it covers posts and competes with the messages button; on a phone it's in reach of the thumb |
| 2026-12-29 | Several small chat windows, each expandable into the chats page | Reading the feed and chatting at the same time |
| 2026-12-29 | The post form grows with its text | The writer sees the whole post |
| 2026-12-29 | Fonts: Gabarito for headings, Figtree for text | The user compared four options and kept the first |
| 2026-12-29 | The animated background is only on login and register | It doesn't compete with text there, and it introduces the lit windows |
| 2026-12-29 | "Just posted" stays in place and fills the space above open chats | Two or three chat windows left a big empty area above them |
| 2026-12-29 | *Back to top* and *new post* sit next to the navbar | Always in the same place, in reach of the thumb on a phone, and clear of the chat windows |
| 2026-12-29 | Messages scroll inside the chats page | A long chat used to push the message field and the side panels down |
| 2026-12-29 | One open chat leaves the page as it is, and profile previews open only on a click | One window is small enough not to collide with anything; cards that opened by themselves were too loud |
| 2026-12-29 | Panel handles react only around the visible handle | An invisible strip over the full height reacted where nothing was shown |
| 2026-12-29 | Settings are sections behind a side menu, not one long page | More settings will come |
| 2026-12-29 | Post visibility needs a save | It decides who sees every old post, so a stray click must not change it |
| 2026-12-29 | People search in the navbar, and a new chat from the chat list | Until now a person could only be found through a recent post |
| 2026-12-29 | Search is part of F1, for logged-in users only | Without it people can't find each other; an open search would make it easy to copy the whole user list |
| 2026-12-29 | A darker focus ring in the light theme than on the canvas | The canvas colour is too faint on light backgrounds |
