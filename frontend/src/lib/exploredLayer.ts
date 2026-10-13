import L from "leaflet";
import type { LatLngPair } from "../types";

export interface ExploredSeries {
  color: string;
  points: LatLngPair[];
}

/**
 * Explored node আঁকার নিজস্ব canvas layer। হাজার হাজার বিন্দু Leaflet marker হিসেবে রাখলে map ধীর
 * হয়ে যায়, তাই প্রতিটা zoom এ একবার project করে সরাসরি pixel আঁকা হয়।
 * সব algorithm একই "ধাপ" পর্যন্ত দেখায়, যাতে কে কত দ্রুত goal এ পৌঁছায় চোখে পড়ে।
 */
export class ExploredLayer extends L.Layer {
  private canvas: HTMLCanvasElement | null = null;
  private series: ExploredSeries[] = [];
  private projected: Float64Array[] = [];
  private projectedZoom = -1;
  private step = 0;

  onAdd(map: L.Map): this {
    this.canvas = L.DomUtil.create("canvas", "leaflet-zoom-hide") as HTMLCanvasElement;
    this.canvas.style.pointerEvents = "none";
    map.getPanes().overlayPane.appendChild(this.canvas);
    map.on("moveend zoomend resize viewreset", this.reset, this);
    this.reset();
    return this;
  }

  onRemove(map: L.Map): this {
    map.off("moveend zoomend resize viewreset", this.reset, this);
    this.canvas?.remove();
    this.canvas = null;
    return this;
  }

  setSeries(series: ExploredSeries[]): void {
    // বড় set আগে আঁকা হয়, যাতে ছোটটা (যেমন A*) উপরে দেখা যায়
    this.series = [...series].sort((a, b) => b.points.length - a.points.length);
    this.projectedZoom = -1;
    this.redraw();
  }

  setStep(step: number): void {
    this.step = step;
    this.redraw();
  }

  private reset = (): void => {
    const map = this._map;
    if (!map || !this.canvas) return;
    const size = map.getSize();
    const dpr = window.devicePixelRatio || 1;
    L.DomUtil.setPosition(this.canvas, map.containerPointToLayerPoint([0, 0]));
    this.canvas.width = size.x * dpr;
    this.canvas.height = size.y * dpr;
    this.canvas.style.width = `${size.x}px`;
    this.canvas.style.height = `${size.y}px`;
    this.redraw();
  };

  private ensureProjected(map: L.Map): void {
    const zoom = map.getZoom();
    if (zoom === this.projectedZoom) return;
    this.projected = this.series.map((s) => {
      const arr = new Float64Array(s.points.length * 2);
      s.points.forEach(([lat, lng], i) => {
        const p = map.project([lat, lng], zoom);
        arr[2 * i] = p.x;
        arr[2 * i + 1] = p.y;
      });
      return arr;
    });
    this.projectedZoom = zoom;
  }

  private redraw(): void {
    const map = this._map;
    const canvas = this.canvas;
    if (!map || !canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (!this.series.length) return;

    this.ensureProjected(map);
    const origin = map.getPixelBounds().min!;
    const w = canvas.width / dpr, h = canvas.height / dpr;
    const size = map.getZoom() >= 15 ? 3 : 2;
    ctx.globalAlpha = 0.55;
    this.series.forEach((s, si) => {
      const arr = this.projected[si];
      const n = Math.min(Math.floor(this.step), s.points.length);
      ctx.fillStyle = s.color;
      for (let i = 0; i < n; i++) {
        const x = arr[2 * i] - origin.x, y = arr[2 * i + 1] - origin.y;
        if (x < -size || y < -size || x > w || y > h) continue;
        ctx.fillRect(x - size / 2, y - size / 2, size, size);
      }
    });
  }
}
