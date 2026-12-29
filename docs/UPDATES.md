# Updating Winston from home

Winston fetches builds you signed. Nobody gets a way in, and nothing installs without a yes at his desk.

## Once, only you can do these

1. **GitHub:** make a **private** repository called `winston-builds`. Tick "Add a README" (an empty repository can't hold a release).
2. **Signing key**, in PowerShell on your laptop. Choose a passphrase you don't use elsewhere:
   `ssh-keygen -t ed25519 -C winston-release -f "$env:USERPROFILE\.ssh\winston_release_ed25519"`
3. **Give Claude two things that are not secret:** the repository's name (`you/winston-builds`) and the line in
   `winston_release_ed25519.pub`. They go into `Winston/winston/release.json`, and Claude makes and tests the build again. Until then updates are off.
4. **Two GitHub keys** (Settings, Developer settings, Fine-grained tokens), each for that one repository only:
   - *Winston reads*: Contents, **Read-only**.
   - *Nate publishes*: Contents, **Read and write**. Keep it in your password manager, never on his PC or the Pi.
5. **Put that build on by hand**, one last time, with the `.cmd` files in its folder: the Pi first, then his PC.
6. **Type the read-only key in twice:** on his PC in Settings, For Nate, "Updates from Nate"; and on the Pi: `sudo winston-update --key`.

## Every time after that

Drop the build's folder on `Publish build to Winston.cmd`. You type the signing passphrase and the publishing key. Winston looks once a
day, or at once with "Check now". He asks, then the Pi updates and checks itself, then the PC. If either isn't right, both go back.

## When it doesn't work: Raspberry Pi Connect, remote shell

- `sudo winston-update --look` shows what is published and what runs.
- `sudo winston-update 0123456789ab` installs that version on the Pi, after the same signature check.
- `sudo winston-update --back` puts back what was there before.

By hand the Pi doesn't wait for the PC, so bring the PC to the same version too.

## Good to know

- The read-only keys expire. Settings then says GitHub doesn't accept the saved key.
- Models and voices (Piper, faces, voice learning) aren't in a release. What is on the Pi stays. A changed model still goes by hand.
- If you lose the signing key, or somebody may have it, make a new one and put a build with the new public key on by hand.
