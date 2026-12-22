(() => {
  // Video: autoplays only when motion is allowed; the button always works.
  const video = document.getElementById("clip");
  const toggle = document.getElementById("play-toggle");
  if (video && toggle) {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const label = () => { toggle.textContent = video.paused ? "Play" : "Pause"; };
    const play = () => video.play().catch(label);
    const applyMotion = () => (reduced.matches ? video.pause() : play());
    video.muted = true;
    video.addEventListener("play", label);
    video.addEventListener("pause", label);
    toggle.addEventListener("click", () => (video.paused ? play() : video.pause()));
    reduced.addEventListener("change", applyMotion);
    toggle.hidden = false;
    applyMotion();
  }

  // Copy buttons: Clipboard API, or select the text so it can be copied by hand.
  const status = document.getElementById("copy-status");
  document.querySelectorAll(".code").forEach((block) => {
    const button = block.querySelector(".copy");
    const code = block.querySelector("code");
    let timer;
    const report = (short, long) => {
      button.textContent = short;
      status.textContent = long;
      clearTimeout(timer);
      timer = setTimeout(() => {
        button.textContent = "Copy";
        status.textContent = "";
      }, 2500);
    };
    button.hidden = false;
    button.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(code.textContent);
        report("Copied", "Copied to clipboard.");
      } catch {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        report("Selected", "Text selected. Copy it with your keyboard.");
      }
    });
  });
})();
