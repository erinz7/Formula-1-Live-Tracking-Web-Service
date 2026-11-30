function startCountdown(el) {
  const target = new Date(el.dataset.utc);

  function tick() {
    const diff = target - new Date();

    if (diff <= 0) {
      el.textContent = "Race in progress";
      clearInterval(timer);
      return;
    }

    const days    = Math.floor(diff / 86400000);
    const hours   = Math.floor(diff / 3600000) % 24;
    const minutes = Math.floor(diff / 60000) % 60;
    const seconds = Math.floor(diff / 1000) % 60;

    el.innerHTML = `
      <div class="cd-unit"><span>${days}</span><small>days</small></div>
      <div class="cd-unit"><span>${hours}</span><small>hrs</small></div>
      <div class="cd-unit"><span>${minutes}</span><small>min</small></div>
      <div class="cd-unit"><span>${seconds}</span><small>sec</small></div>
    `;
  }

  tick();
  const timer = setInterval(tick, 1000);
}

document.querySelectorAll("[data-countdown]").forEach(startCountdown);