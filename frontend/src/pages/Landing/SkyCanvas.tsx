import { useEffect, useRef } from "react";

interface Star {
  x: number;
  y: number;
  depth: number;
  radius: number;
  phase: number;
  speed: number;
  tint: number;
}

const LINK_RADIUS = 150;
const LINKS_PER_STAR = 2;

/**
 * Decorative star chart. Stars drift with pointer parallax and twinkle;
 * stars near the pointer are joined into a constellation. Colours come from
 * CSS (`color` for stars, `--sky-link` for lines) so both themes work. It
 * pauses when offscreen or hidden and renders one still frame when the user
 * prefers reduced motion.
 */
export default function SkyCanvas({ className }: { className?: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const context = canvas?.getContext("2d");
    if (!canvas || !context) return;
    const ctx = context;
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ?? false;

    let width = 0;
    let height = 0;
    let stars: Star[] = [];
    let frame = 0;
    let running = false;
    let visible = true;
    let starColor = "#fff";
    let linkColor = "rgba(149,139,255,0.5)";
    let accentColors: string[] = [];
    const pointer = { x: 0, y: 0, tx: 0, ty: 0, inside: false, strength: 0 };

    const readColors = () => {
      const style = getComputedStyle(canvas);
      starColor = style.color || starColor;
      linkColor = style.getPropertyValue("--sky-link").trim() || linkColor;
      accentColors = ["--sky-tint-1", "--sky-tint-2", "--sky-tint-3"]
        .map((name) => style.getPropertyValue(name).trim())
        .filter(Boolean);
    };

    const seed = () => {
      const count = Math.max(70, Math.min(360, Math.round((width * height) / 2400)));
      stars = Array.from({ length: count }, () => {
        const depth = 0.25 + Math.random() * 0.75;
        return {
          x: Math.random() * width,
          y: Math.random() * height,
          depth,
          radius: 0.35 + depth * depth * 1.25 + (Math.random() < 0.04 ? 0.9 : 0),
          phase: Math.random() * Math.PI * 2,
          speed: 0.6 + Math.random() * 1.4,
          tint: Math.random() < 0.12 ? Math.floor(Math.random() * 3) : -1,
        };
      });
    };

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = Math.max(1, rect.width);
      height = Math.max(1, rect.height);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      readColors();
      seed();
      if (reduceMotion) draw(0);
    };

    const project = (star: Star) => {
      const offsetX = (pointer.x - width / 2) * 0.03 * star.depth;
      const offsetY = (pointer.y - height / 2) * 0.03 * star.depth;
      return { x: star.x - offsetX, y: star.y - offsetY };
    };

    function draw(time: number) {
      ctx.clearRect(0, 0, width, height);
      pointer.x += (pointer.tx - pointer.x) * 0.08;
      pointer.y += (pointer.ty - pointer.y) * 0.08;
      pointer.strength += ((pointer.inside ? 1 : 0) - pointer.strength) * 0.06;

      const near: Array<{ x: number; y: number; d: number }> = [];
      for (const star of stars) {
        const { x, y } = project(star);
        const twinkle = reduceMotion ? 0.8 : 0.55 + 0.45 * Math.sin(time * 0.001 * star.speed + star.phase);
        ctx.globalAlpha = Math.min(1, 0.25 + star.depth * 0.75 * twinkle);
        ctx.fillStyle = star.tint >= 0 && accentColors[star.tint] ? accentColors[star.tint] : starColor;
        ctx.beginPath();
        ctx.arc(x, y, star.radius, 0, Math.PI * 2);
        ctx.fill();
        if (pointer.strength > 0.02) {
          const d = Math.hypot(x - pointer.x, y - pointer.y);
          if (d < LINK_RADIUS) near.push({ x, y, d });
        }
      }

      if (near.length > 1) {
        ctx.strokeStyle = linkColor;
        ctx.lineWidth = 0.8;
        for (const a of near) {
          const neighbours = near
            .filter((b) => b !== a)
            .map((b) => ({ b, d: Math.hypot(a.x - b.x, a.y - b.y) }))
            .sort((p, q) => p.d - q.d)
            .slice(0, LINKS_PER_STAR);
          for (const { b, d } of neighbours) {
            if (d > LINK_RADIUS * 0.85) continue;
            ctx.globalAlpha = pointer.strength * (1 - a.d / LINK_RADIUS) * (1 - d / LINK_RADIUS) * 0.9;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
        for (const a of near) {
          ctx.globalAlpha = pointer.strength * (1 - a.d / LINK_RADIUS) * 0.35;
          ctx.fillStyle = linkColor;
          ctx.beginPath();
          ctx.arc(a.x, a.y, 3.2, 0, Math.PI * 2);
          ctx.fill();
        }
      }
      ctx.globalAlpha = 1;
    }

    const loop = (time: number) => {
      if (!running) return;
      draw(time);
      frame = requestAnimationFrame(loop);
    };
    const start = () => {
      if (running || reduceMotion || !visible || document.visibilityState !== "visible") return;
      running = true;
      frame = requestAnimationFrame(loop);
    };
    const stop = () => {
      running = false;
      cancelAnimationFrame(frame);
    };

    const host = canvas.parentElement ?? canvas;
    const onMove = (event: PointerEvent) => {
      const rect = canvas.getBoundingClientRect();
      pointer.tx = event.clientX - rect.left;
      pointer.ty = event.clientY - rect.top;
      pointer.inside = true;
    };
    const onLeave = () => {
      pointer.inside = false;
      pointer.tx = width / 2;
      pointer.ty = height / 2;
    };
    const onVisibility = () => (document.visibilityState === "visible" ? start() : stop());

    resize();
    pointer.x = pointer.tx = width / 2;
    pointer.y = pointer.ty = height / 2;

    const resizeObserver = typeof ResizeObserver !== "undefined" ? new ResizeObserver(resize) : null;
    resizeObserver?.observe(canvas);
    const intersection = typeof IntersectionObserver !== "undefined"
      ? new IntersectionObserver(([entry]) => {
          visible = entry.isIntersecting;
          if (visible) start();
          else stop();
        })
      : null;
    intersection?.observe(canvas);
    const themeObserver = new MutationObserver(() => {
      readColors();
      if (reduceMotion) draw(0);
    });
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    host.addEventListener("pointermove", onMove);
    host.addEventListener("pointerleave", onLeave);
    document.addEventListener("visibilitychange", onVisibility);
    start();

    return () => {
      stop();
      resizeObserver?.disconnect();
      intersection?.disconnect();
      themeObserver.disconnect();
      host.removeEventListener("pointermove", onMove);
      host.removeEventListener("pointerleave", onLeave);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  return <canvas ref={canvasRef} className={className ? `sky-canvas ${className}` : "sky-canvas"} aria-hidden="true" />;
}
