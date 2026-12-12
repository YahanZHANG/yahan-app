// クリスマスのデザイン: <canvas data-christmas-snow> に、ふわふわ降る雪ときらめきを描く。
// 画面に見えていないとき・タブが裏にあるとき・「視差効果を減らす」設定のときは止める。
(function () {
    var canvases = document.querySelectorAll("canvas[data-christmas-snow]");
    if (!canvases.length) return;

    var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    function rand(min, max) { return min + Math.random() * (max - min); }

    function setup(canvas) {

        var ctx = canvas.getContext("2d");
        var flakes = [];
        var sparkles = [];
        var width = 0;
        var height = 0;
        var running = false;
        var visible = true;
        var last = 0;
        var time = 0;

        function makeFlake(anywhere) {
            var depth = rand(0.35, 1);
            return {
                x: rand(0, width),
                y: anywhere ? rand(-0.1, 1) * height : rand(-20, -4),
                r: (0.8 + depth * 2.4) * rand(0.8, 1.2),
                depth: depth,
                speed: 14 + depth * 26,
                sway: rand(6, 18) * depth,
                swaySpeed: rand(0.6, 1.4),
                phase: rand(0, Math.PI * 2),
                // 大きめの手前の雪だけ、結晶の形にする
                crystal: depth > 0.85 && Math.random() < 0.5,
                rot: rand(0, Math.PI),
                spin: rand(-0.8, 0.8),
            };
        }

        function makeSparkle() {
            return {
                x: rand(0, width),
                y: rand(0, height * 0.7),
                phase: rand(0, Math.PI * 2),
                speed: rand(1.2, 2.4),
            };
        }

        function resize() {
            var rect = canvas.getBoundingClientRect();
            var ratio = Math.min(window.devicePixelRatio || 1, 2);
            width = Math.max(rect.width, 1);
            height = Math.max(rect.height, 1);
            canvas.width = Math.round(width * ratio);
            canvas.height = Math.round(height * ratio);
            ctx.setTransform(ratio, 0, 0, ratio, 0, 0);

            var count = Math.round(Math.min(Math.max(width * height / 2200, 30), 90));
            flakes = [];
            for (var i = 0; i < count; i++) flakes.push(makeFlake(true));
            flakes.sort(function (a, b) { return a.depth - b.depth; });
            sparkles = [];
            for (var j = 0; j < 6; j++) sparkles.push(makeSparkle());
            draw(0);
        }

        function drawCrystal(flake) {
            var arm = flake.r * 2.2;
            ctx.save();
            ctx.translate(flake.x, flake.y);
            ctx.rotate(flake.rot);
            ctx.strokeStyle = "rgba(255, 255, 255, 0.9)";
            ctx.lineWidth = 1.1;
            ctx.lineCap = "round";
            ctx.beginPath();
            for (var k = 0; k < 6; k++) {
                var a = k * Math.PI / 3;
                var cx = Math.cos(a);
                var cy = Math.sin(a);
                ctx.moveTo(0, 0);
                ctx.lineTo(cx * arm, cy * arm);
                // 枝の先の小さな「V」
                var bx = cx * arm * 0.6;
                var by = cy * arm * 0.6;
                ctx.moveTo(bx, by);
                ctx.lineTo(bx + Math.cos(a + 0.7) * arm * 0.35, by + Math.sin(a + 0.7) * arm * 0.35);
                ctx.moveTo(bx, by);
                ctx.lineTo(bx + Math.cos(a - 0.7) * arm * 0.35, by + Math.sin(a - 0.7) * arm * 0.35);
            }
            ctx.stroke();
            ctx.restore();
        }

        function draw(dt) {
            time += dt;
            ctx.clearRect(0, 0, width, height);

            // ときどき光る、星のきらめき
            for (var s = 0; s < sparkles.length; s++) {
                var sp = sparkles[s];
                var glow = Math.max(0, Math.sin(time * sp.speed + sp.phase));
                if (glow < 0.05) {
                    if (Math.sin(time * sp.speed + sp.phase - 0.1) > Math.sin(time * sp.speed + sp.phase)) {
                        sp.x = rand(0, width);
                        sp.y = rand(0, height * 0.7);
                    }
                    continue;
                }
                var len = 3 + glow * 5;
                ctx.strokeStyle = "rgba(255, 244, 200," + (glow * 0.9).toFixed(3) + ")";
                ctx.lineWidth = 1;
                ctx.beginPath();
                ctx.moveTo(sp.x - len, sp.y);
                ctx.lineTo(sp.x + len, sp.y);
                ctx.moveTo(sp.x, sp.y - len);
                ctx.lineTo(sp.x, sp.y + len);
                ctx.stroke();
            }

            // ゆるい風
            var breeze = Math.sin(time * 0.25) * 10;

            for (var i = 0; i < flakes.length; i++) {
                var flake = flakes[i];
                flake.y += flake.speed * dt;
                flake.x += (breeze * flake.depth + Math.sin(time * flake.swaySpeed + flake.phase) * flake.sway) * dt;
                flake.rot += flake.spin * dt;

                if (flake.y > height + 6) {
                    var depth = flake.depth;
                    flakes[i] = makeFlake(false);
                    flakes[i].depth = depth;
                    continue;
                }
                if (flake.x > width + 6) flake.x = -6;
                if (flake.x < -6) flake.x = width + 6;

                if (flake.crystal) {
                    drawCrystal(flake);
                } else {
                    ctx.beginPath();
                    ctx.fillStyle = "rgba(255, 255, 255," + (0.45 + flake.depth * 0.5).toFixed(3) + ")";
                    ctx.arc(flake.x, flake.y, flake.r, 0, Math.PI * 2);
                    ctx.fill();
                }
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
