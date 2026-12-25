import { useEffect, useRef } from "react";
import { calm } from "./theme.js";

const ALONG = 220;
const ACROSS = 20;
const YELLOW = [1, 0.882, 0.302];
const BLUE = [0.239, 0.608, 1];

const VERTEX = `#version 300 es
in vec2 spot; // along 0 to 1, across -1 to 1
uniform float time, side, joined, narrow, aspect, force;
uniform vec2 pointer;
out vec2 at;
out float facing;

// The middle of a ribbon. x and y go from 0 to 1, y down.
vec2 middle(float s) {
  float rise = s * s * (3.0 - 2.0 * s);
  vec2 wide = vec2(mix(0.40, 1.12, s), mix(1.34, 0.16, rise));
  vec2 tall = vec2(mix(-0.12, 1.12, s), mix(1.02, 0.80, rise));
  vec2 p = mix(wide, tall, narrow);
  float swing = cos(s * 6.2 - 0.4 + time * 0.16) * mix(0.17, 0.075, narrow) * (1.0 - joined);
  p.y += side * swing + sin(s * 5.0 + time * 0.34 + side * 1.4 * (1.0 - joined)) * mix(0.05, 0.02, narrow);
  p.x += side * swing * 0.35 * (1.0 - narrow);
  return p;
}

void main() {
  float s = spot.x;
  vec2 here = middle(s);
  vec2 ahead = middle(s + 0.004) - here;
  ahead.x *= aspect;
  vec2 normal = normalize(vec2(-ahead.y, ahead.x));
  normal.x /= aspect;
  // A flat ribbon that turns around its middle line looks wide and thin in turn.
  float turn = cos(s * 5.2 + time * 0.36 + side * 1.2 * (1.0 - joined) + spot.y * 0.5);
  vec2 p = here + normal * spot.y * mix(0.17, 0.085, narrow) * (0.22 + 0.78 * turn);
  vec2 away = (p - pointer) * vec2(aspect, 1.0);
  p += (p - pointer) * exp(-dot(away, away) * 14.0) * 0.5 * force;
  at = spot;
  facing = turn;
  gl_Position = vec4(p.x * 2.0 - 1.0, 1.0 - p.y * 2.0, 0.0, 1.0);
}`;

const FRAGMENT = `#version 300 es
precision highp float;
in vec2 at;
in float facing;
uniform vec3 ink;
uniform float shown;
out vec4 colour;
void main() {
  // Fine threads, which melt into a flat colour where they get too thin to draw.
  float place = at.y * 26.0;
  float soft = fwidth(place);
  float thread = smoothstep(0.32 - soft, 0.32 + soft, abs(fract(place) - 0.5));
  thread = mix(thread, 0.4, smoothstep(0.35, 0.8, soft));
  float edge = fwidth(at.y);
  float inside = 1.0 - smoothstep(1.0 - edge * 1.5, 1.0, abs(at.y));
  float amount = mix(1.0, 0.62, thread * (0.45 + 0.55 * abs(facing)));
  amount *= inside * (1.0 - smoothstep(shown - 0.03, shown, at.x));
  colour = vec4(mix(vec3(1.0), ink, amount), 1.0);
}`;

function build(gl) {
  const program = gl.createProgram();
  for (const [kind, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
    const shader = gl.createShader(kind);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    gl.attachShader(program, shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);

  const spots = [];
  for (let i = 0; i < ALONG; i++)
    for (let j = 0; j < ACROSS; j++) {
      const [s, t] = [i / ALONG, (i + 1) / ALONG];
      const [a, b] = [(j / ACROSS) * 2 - 1, ((j + 1) / ACROSS) * 2 - 1];
      spots.push(s, a, t, a, s, b, s, b, t, a, t, b);
    }
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(spots), gl.STATIC_DRAW);
  const spot = gl.getAttribLocation(program, "spot");
  gl.enableVertexAttribArray(spot);
  gl.vertexAttribPointer(spot, 2, gl.FLOAT, false, 0, 0);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.DST_COLOR, gl.ZERO); // multiply, as ink on paper does
  gl.clearColor(1, 1, 1, 1);
  const names = ["time", "side", "joined", "narrow", "aspect", "force", "pointer", "ink", "shown"];
  return {
    count: spots.length / 2,
    at: Object.fromEntries(names.map((name) => [name, gl.getUniformLocation(program, name)])),
  };
}

/**
 * Two ribbons of ink, the tests and the code. The colours are multiplied, so the green where they
 * cross is made by the two inks and is not a third colour. `joined`: both lie on the same line.
 */
export default function Ribbons({ joined = false, className = "" }) {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    const gl = canvas.getContext("webgl2", { alpha: false, antialias: true });
    const drawing = gl && build(gl);
    if (!drawing) {
      canvas.hidden = true; // the page works without the picture
      return;
    }
    const still = calm();
    const pointer = { x: 0, y: 0, force: 0, wanted: 0 };
    let frame = 0;
    let start = null;
    let seen = false;

    const draw = (time, shown) => {
      const { at, count } = drawing;
      const aspect = canvas.width / canvas.height;
      gl.clear(gl.COLOR_BUFFER_BIT);
      gl.uniform1f(at.time, time);
      gl.uniform1f(at.joined, joined ? 1 : 0);
      gl.uniform1f(at.narrow, aspect < 1 ? 1 : 0);
      gl.uniform1f(at.aspect, aspect);
      gl.uniform1f(at.force, pointer.force);
      gl.uniform2f(at.pointer, pointer.x, pointer.y);
      gl.uniform1f(at.shown, shown * 1.05);
      for (const [side, ink] of [[-1, YELLOW], [1, BLUE]]) {
        gl.uniform1f(at.side, side);
        gl.uniform3fv(at.ink, ink);
        gl.drawArrays(gl.TRIANGLES, 0, count);
      }
    };
    const loop = (now) => {
      start ??= now;
      const time = (now - start) / 1000;
      pointer.force += (pointer.wanted - pointer.force) * 0.06;
      draw(time, 1 - (1 - Math.min(time / 1.8, 1)) ** 4);
      frame = requestAnimationFrame(loop);
    };
    const resize = () => {
      const scale = Math.min(window.devicePixelRatio, 2);
      canvas.width = Math.max(Math.round(canvas.clientWidth * scale), 1);
      canvas.height = Math.max(Math.round(canvas.clientHeight * scale), 1);
      gl.viewport(0, 0, canvas.width, canvas.height);
      if (still) draw(2, 1);
    };
    const move = (event) => {
      if (event.pointerType === "touch") return;
      const box = canvas.getBoundingClientRect();
      pointer.x = (event.clientX - box.left) / box.width;
      pointer.y = (event.clientY - box.top) / box.height;
      pointer.wanted = pointer.y > 0 && pointer.y < 1 ? 1 : 0;
    };
    const sizes = new ResizeObserver(resize);
    const sight = new IntersectionObserver(([entry]) => {
      seen = entry.isIntersecting;
      cancelAnimationFrame(frame);
      if (seen && !still) frame = requestAnimationFrame(loop);
    });
    sizes.observe(canvas);
    sight.observe(canvas);
    window.addEventListener("pointermove", move, { passive: true });
    return () => {
      cancelAnimationFrame(frame);
      sizes.disconnect();
      sight.disconnect();
      window.removeEventListener("pointermove", move);
    };
  }, [joined]);
  return <canvas ref={ref} aria-hidden="true" className={`pointer-events-none ${className}`} />;
}
