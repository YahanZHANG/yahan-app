// お正月のデザイン: <canvas data-newyear-sky> に、ひらひら舞う金箔と梅の花びら、ときどき光るきらめきを描く。
// 画面に見えていないとき・タブが裏にあるとき・「視差効果を減らす」設定のときは止める。
(function () {
    var canvases = document.querySelectorAll("canvas[data-newyear-sky]");
    if (!canvases.length) return;

    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function rand(min, max) { return min + Math.random() * (max - min); }

    function setup(canvas) {
        var ctx = canvas.getContext("2d");
        var bits = [];
        var sparkles = [];
        var width = 0;
        var height = 0;
        var running = false;
        var visible = true;
        var last = 0;
        var time = 0;

        function makeBit(anywhere) {
            var depth = rand(0.4, 1);
            var petal = Math.random() < 0.3;
            return {
                x: rand(0, width),
                y: anywhere ? rand(-0.1, 1) * height : rand(-16, -4),
                size: (petal ? 2.6 : 2) + depth * 2.6,
                depth: depth,
                petal: petal,
                speed: 8 + depth * 16,
                sway: rand(8, 20) * depth,
                swaySpeed: rand(0.5, 1.2),
                phase: rand(0, Math.PI * 2),
                rot: rand(0, Math.PI * 2),
                spin: rand(-2.2, 2.2),
                flip: rand(1.5, 3.5),
            };
        }

        function makeSparkle() {
            return { x: rand(0, width), y: rand(0, height * 0.6), phase: rand(0, Math.PI * 2), speed: rand(1.2, 2.4) };
        }

        function resize() {
            var rect = canvas.getBoundingClientRect();
            var ratio = Math.min(window.devicePixelRatio || 1, 2);
            width = Math.max(rect.width, 1);
            height = Math.max(rect.height, 1);
            canvas.width = Math.round(width * ratio);
            canvas.height = Math.round(height * ratio);
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

            var count = Math.round(Math.min(Math.max(width * height / 5000, 14), 40));
            bits = [];
            for (var i = 0; i < count; i++) bits.push(makeBit(true));
            bits.sort(function (a, b) { return a.depth - b.depth; });
            sparkles = [];
            for (var j = 0; j < 6; j++) sparkles.push(makeSparkle());
            draw(0);
        }

        function drawBit(bit) {
            // くるくる回って、表と裏で光り方が変わる
            var face = Math.cos(time * bit.flip + bit.phase);
            ctx.save();
            ctx.translate(bit.x, bit.y);
            ctx.rotate(bit.rot);
            ctx.scale(1, Math.max(Math.abs(face), 0.15));
            if (bit.petal) {
                ctx.fillStyle = "rgba(255, 183, 206," + (0.55 + bit.depth * 0.4).toFixed(3) + ")";
                ctx.beginPath();
                ctx.ellipse(0, 0, bit.size, bit.size * 0.62, 0, 0, Math.PI * 2);
                ctx.fill();
            } else {
                var light = 0.55 + Math.abs(face) * 0.45;
                ctx.fillStyle = "rgba(" + Math.round(230 + 25 * light) + "," + Math.round(170 + 60 * light) + "," + Math.round(60 + 90 * light) + "," + (0.6 + bit.depth * 0.35).toFixed(3) + ")";
                ctx.fillRect(-bit.size / 2, -bit.size / 2, bit.size, bit.size * 0.8);
            }
            ctx.restore();
        }

        function draw(dt) {
            time += dt;
            ctx.clearRect(0, 0, width, height);

            for (var s = 0; s < sparkles.length; s++) {
                var sp = sparkles[s];
                var glow = Math.max(0, Math.sin(time * sp.speed + sp.phase));
                if (glow < 0.05) {
                    if (Math.sin(time * sp.speed + sp.phase - 0.1) > Math.sin(time * sp.speed + sp.phase)) {
                        sp.x = rand(0, width);
                        sp.y = rand(0, height * 0.6);
                    }
                    continue;
                }
                var len = 3 + glow * 5;
                ctx.strokeStyle = "rgba(255, 236, 180," + (glow * 0.9).toFixed(3) + ")";
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(sp.x - len, sp.y);
                ctx.lineTo(sp.x + len, sp.y);
                ctx.moveTo(sp.x, sp.y - len);
                ctx.lineTo(sp.x, sp.y + len);
                ctx.stroke();
            }

            var breeze = Math.sin(time * 0.22) * 12;
            for (var i = 0; i < bits.length; i++) {
                var bit = bits[i];
                bit.y += bit.speed * dt;
                bit.x += (breeze * bit.depth + Math.sin(time * bit.swaySpeed + bit.phase) * bit.sway) * dt;
                bit.rot += bit.spin * dt;
                if (bit.y > height + 6) {
                    var depth = bit.depth;
                    bits[i] = makeBit(false);
                    bits[i].depth = depth;
                    continue;
                }
                if (bit.x > width + 6) bit.x = -6;
                if (bit.x < -6) bit.x = width + 6;
                drawBit(bit);
            }
        }

        function frame(now) {
            if (!running) return;
            var dt = last ? Math.min((now - last) / 1000, 0.05) : 0;
            last = now;
            draw(dt);
            requestAnimationFrame(frame);
        }

        function update() {
            var should = visible && !document.hidden && !reduce;
            if (should && !running) {
                running = true;
                last = 0;
                requestAnimationFrame(frame);
            } else if (!should) {
                running = false;
            }
        }

        resize();
        window.addEventListener("resize", resize);
        document.addEventListener("visibilitychange", update);
        if (window.IntersectionObserver) {
            new IntersectionObserver(function (entries) {
                visible = entries[0].isIntersecting;
                update();
            }).observe(canvas);
        }
        update();
    }

    Array.prototype.forEach.call(canvases, setup);
})();
