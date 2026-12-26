# Open and sync Overleaf projects on a Mac

In Situ TeX 1.9 offers experimental manual and automatic sync.
Automatic sync starts off. Start with a duplicate project and
keep a backup. Local editing works without an account or Git.

For sync, use an Overleaf project with Git access and install Apple's
Command Line Tools or Xcode. If needed, run `xcode-select --install` in
Terminal and follow Apple's prompts. In Situ TeX checks for Git without
starting an installer. Use the built-in editor and Python for linked
projects. If you selected custom paths, clear those two fields in Settings
and reopen the app. You can keep a custom TeX tools folder.

## Open a paper

1. Choose **File → Open from Overleaf…** (⌥⌘O). Paste the address of the
   open project from your browser or its HTTPS Git address. Use the project
   page itself and omit any query or fragment. Invitation links won’t work.
2. Check the project ID before continuing. For a new project, paste your
   Overleaf Git token into the secure Mac prompt. The address is already
   set. Leave **Remember** off to keep the token for this session only,
   or choose Keychain storage for this project. See the
   [Git token guide](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration/git-integration-authentication-tokens).
3. Review the downloaded files and choose the main document. You can
   give the local copy a name to distinguish papers that use `main.tex`.
   That name stays on the Mac. Only choose **Trust and Open** for projects
   you trust. TeX and local packages run with your permissions.
4. Edit on the typeset page or in the LaTeX source. Applied changes save
   locally. An unapplied source draft stays separate until you apply it.
   **File → Save a Copy…** exports a separate ZIP of the applied project.

## Exchange edits

Choose **Overleaf → Sync Now** (⌥⌘S) to fetch and merge changes and send
local edits. Check the name and project ID in the window
and in the first-send prompt. Each project has its own first-send approval.

**Take care with review history.** Git updates can move or remove Overleaf
review comments and tracked changes. If you need that history, work on a
duplicate project or keep the local copy disconnected. See
[Overleaf’s Git guide](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration).
In Situ TeX comments written as `\todo` and line spacing written with
`setspace` travel with the source files.

- **Trust and Apply** approves downloaded changes for local use. If you
  cancel this prompt, the current local files stay in place. Any edits
  already sent to Overleaf remain there.
- **Review Changes…** recovers unresolved conflicts. Compare both versions
  with the common original. Choose a resolution, then use **Sync Now**
  again to recheck and send it.
- **Saved Overleaf Projects…** in File or Overleaf opens a saved copy
  offline. The app reopens the last linked workspace on launch. Use
  **Return to Local Editor** for ordinary local files.
- **Pause Sync** retains the link. **Disconnect** keeps the local copy,
  including unsent edits, and stops exchange. Reopening the address creates
  a fresh link. The earlier copy stays in Saved Overleaf Projects.
- **Replace Token…** lets you correct a rejected login. Resume sync if
  paused. **Forget Saved Token…** clears this Mac’s saved credential for
  the project. Revocation is separate in Overleaf’s account settings.

## Automatic sync

Automatic sync starts **Off** for new projects and copies saved before
1.9.0. Upgrading to 1.9.1 keeps existing schedules. Check your agreement
before enabling scheduled Git access.
[Overleaf’s Git guide](https://docs.overleaf.com/integrations-and-add-ons/git-integration-and-github-synchronization/git-integration)
warns about rate limits from frequent checks. The intervals below are
app settings. They do not establish permission under
[Overleaf’s terms](https://www.overleaf.com/legal).

1. Open the project and choose **Overleaf → Automatic Sync → Every 10
   Minutes**, or choose 15, 30 or 60 minutes. Confirm the project and
   the warning about review history. This authorizes sending saved edits,
   including any already waiting on this Mac.
2. Keep editing. The window shows the project and sync status. Open
   **Overleaf** to see the next check or why it is waiting. **Sync Now**
   is still available between checks.
3. For **Update waiting**, choose **Sync Now** and review the incoming files
   before **Trust and Apply**. No downloaded changes run automatically.
   For **Review needed**, choose **Review Changes…**, resolve the conflicts,
   then use **Sync Now**. Further automatic checks wait for these decisions.
4. Choose **Pause Sync** to stop both automatic and manual sync until
   you resume. Choose **Automatic Sync → Off** to return to manual sync.
   The interval and pause choice survive closing the project. Disconnecting
   clears the schedule.

Only the active, visible project checks for changes. Checks wait for a
break in typing, skip unapplied drafts, selections and dialogs, and stop
after 15 minutes of inactivity. An overdue check can run shortly after
you return, reopen the project, wake the Mac or reconnect. Missed checks
do not pile up. Temporary failures delay retries. A service retry deadline
also applies to **Sync Now**.

Each check fetches the latest version before sending. Independent edits
can merge and reach Overleaf while downloaded changes await local approval.
If you keep typing during a send, new edits stay queued for a later check.
Local saves continue offline. A check never asks for credentials. If the
token is unavailable, use **Sync Now** to sign in. If Overleaf refused the
token, choose **Replace Token…**, **Resume Sync**, then **Sync Now**.

## Scope

This build opens projects by address. The saved list contains local copies
you have opened here. It does not enumerate your account. Your account
needs Git access to each project and write permission to send changes.

The local editor still uses XeLaTeX, supports UTF-8 source and has a
100-rendered-page limit. Results can differ from an Overleaf project
configured for a different compiler or TeX installation. Computed file
paths, unsupported render inputs and unusual TeX workflows may need
source edits. A link can preserve files that the local renderer does
not display. Unsafe paths, symlinks, submodules, LFS and unsupported
branch layouts are refused.

## Where your work lives

### Working folders in the 1.9.1 Mac app

The regular app gives each paper a folder under `~/Documents/Overleaf/`
by default. Open a paper and choose **Overleaf → Show in Finder** to see
its actual location. The folder contains ordinary LaTeX, BibTeX, figure
and supporting files with the original subfolders. Applied edits go into
those files as you work, including when you are offline or disconnected.
Allow access to Documents if macOS asks.

- Choose **In Situ TeX → Settings… → Overleaf Projects Folder** to set the
  parent folder for new projects. Clear the field to restore the default.
  Existing projects stay where they are.
- When opening a new project, give it a local name and optionally choose
  another parent folder. A name already in use gets a numbered suffix.
- To relocate an existing paper use **Overleaf → Change Project Folder…**.
  Choose the folder that should contain the paper. On the same disk the
  app moves the project folder. On a different disk it copies the applied
  project files and leaves the original in place. Check the new location
  in Finder before removing an old copy. Moving a folder yourself in Finder
  breaks its link to the editor.
- Use an APFS disk for working folders. Some disks, including Mac OS
  Extended (HFS+), cannot perform the file exchange used to protect
  concurrent edits. In Situ TeX checks a new location before switching.

### Editing in another app

Save in your other editor. In Situ TeX checks the open project for changes
and prompts you to review them. You can also choose **Overleaf → Review
Folder Changes…**. Review added, changed and removed files. Select **Trust
and Reload** only if you trust the new files. Reload clears Undo. If the
files change again during review you need to review the new version.

Until you accept the changes or restore the old files, the editor protects
the changed files against saves and syncs. If you have a draft or unsaved
text in In Situ TeX, use **Review Folder Changes…** and save a recovery ZIP
outside the project first. It contains the editor's version, including your
draft. After reloading you can compare the two versions. A reload turns off
automatic sync for that paper. Review the files before authorizing another
send or turning automatic sync back on.

Avoid storing unrelated files in a project folder. Newly added files can
become part of the next sync. Common TeX build products and editor backup
files are ignored unless already tracked. Restore a missing main file
before reloading. Avoid symbolic links inside the project.

### Private history and older versions

The regular app keeps version history, pending sync information, unapplied
drafts and recovery data in `~/Library/Application Support/In Situ TeX/Overleaf`.
Leave that directory intact. In 1.9.0 it also holds the only live local
copy. Opening one of those projects in 1.9.1 creates ordinary files from
the latest applied version, including unsent edits. **File → Save a Copy…**
exports a separate ZIP. Keep backups of anything you haven't sent.

The optional source build (`bash macos/build.sh --overleaf`) uses a
different workspace named `Overleaf Projects` and separate Keychain
entries. The downloaded app does not import those copies or credentials.
Finish or back up pending edits in the original app before opening the
same project by address in the downloaded app.
