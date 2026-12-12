Watch Party lets two people watch a video together from separate computers. Either person can host. A Mac and a Windows PC can watch together.

## Download and open

Choose your ZIP under **Assets** below. Both packages include Python and the Tailscale connection helper. The Python version already installed on your computer can stay as it is.

- **Mac with Apple silicon, macOS 14 or newer.** Double-click the macOS ZIP to extract it, then open **Watch Party.app**.
- **Windows 11 x64.** Right-click the Windows ZIP and choose **Extract All**. Open **Watch Party.exe** inside the extracted **Watch Party** folder and keep its support files in that folder.

Watch Party opens in your default browser. If a tab doesn’t open, go to [Watch Party on this computer](http://127.0.0.1:5000).

The Mac app is ad-hoc signed and the Windows app is unsigned, so you might see a first-launch prompt. If you trust the Mac ZIP and macOS blocks the app, try opening it once, then look for **Open Anyway** under **System Settings → Privacy & Security**. [Apple’s instructions](https://support.apple.com/en-us/102445)

## Watch together

1. **Host.** Select **Host a room**, then **Start setup** if prompted. Sign in to Tailscale, return to Watch Party, choose an MP4, and select **Create room**.
2. **Invite.** For a new guest, open **First time watching with this guest?** and follow the prompts to add a one-time Tailscale invitation. Copy the combined link and send it to your guest. For a returning guest, select **Copy room invite**.
3. **Guest.** Start Watch Party, then open the host’s link or paste it into **Join a room**. If the link includes setup, select **Accept setup invite** and sign in with your own account. Return to Watch Party and select **Connect and join**, or **Join room** if you’re already connected. The guest player opens when the room is ready.
4. **Host.** Select **Open player** and keep Watch Party running while you watch.

Watch Party remembers the connection for next time. If the guest sees a device approval message, the network owner can approve that computer from [Tailscale’s Machines page](https://console.tailscale.com/admin/machines).

## Build from source

The source build uses Python 3.13, Node.js 22.12 or newer, and Go 1.27.4 or newer. If you have another Python version, you can keep it and create a dedicated Python 3.13 environment for Watch Party. [Source setup for macOS and Windows](https://github.com/haideraqeeb/axis#build-and-run-from-source)
