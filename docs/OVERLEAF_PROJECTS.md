# Open and sync Overleaf projects on a Mac

Manual sync is experimental in In Situ TeX 1.8. Start with a duplicate
project and keep a backup. Local editing works without an account or Git.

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
local edits. Sync is manual. Check the name and project ID in the window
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

The downloaded app keeps its copies in
`~/Library/Application Support/In Situ TeX/Overleaf`. **Save a Copy…**
exports a portable ZIP. Keep a separate backup of anything you haven't
sent, including unapplied drafts.

The optional source build (`bash macos/build.sh --overleaf`) uses a
different workspace named `Overleaf Projects` and separate Keychain
entries. The downloaded app does not import those copies or credentials.
Finish or back up pending edits in the original app before opening the
same project by address in the downloaded app.
