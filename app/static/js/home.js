(function () {
    function pad(n) { return String(n).padStart(2, '0'); }

    // Race countdown
    document.querySelectorAll('[data-countdown]').forEach(function (box) {
        var target = new Date(box.dataset.utc);
        if (isNaN(target)) { return; }
        var units = {
            d: box.querySelector('[data-unit="d"]'),
            h: box.querySelector('[data-unit="h"]'),
            m: box.querySelector('[data-unit="m"]'),
            s: box.querySelector('[data-unit="s"]')
        };
        var timer;

        function tick() {
            var diff = target - new Date();
            if (diff <= 0) {
                clearInterval(timer);
                box.classList.add('is-live');
                box.textContent = 'Race day';
                return;
            }
            units.d.textContent = Math.floor(diff / 86400000);
            units.h.textContent = pad(Math.floor(diff / 3600000) % 24);
            units.m.textContent = pad(Math.floor(diff / 60000) % 60);
            units.s.textContent = pad(Math.floor(diff / 1000) % 60);
        }

        tick();
        timer = setInterval(tick, 1000);
    });

    // Session times in the visitor's own time zone
    var converted = false;
    document.querySelectorAll('.local-time').forEach(function (el) {
        var when = new Date(el.dataset.utc);
        if (isNaN(when)) { return; }
        el.textContent = when.toLocaleString(undefined, {
            weekday: 'short', day: 'numeric', month: 'short',
            hour: 'numeric', minute: '2-digit'
        });
        converted = true;
    });
    if (converted) {
        document.querySelectorAll('[data-tz-note]').forEach(function (n) { n.hidden = false; });
    }
})();