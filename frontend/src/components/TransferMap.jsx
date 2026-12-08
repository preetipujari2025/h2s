import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { fmtInt } from "../api.js";
import { Badge } from "./Ui.jsx";

const RISK_COLORS = {
  CRITICAL: "#dc2626",
  HIGH: "#f59e0b",
  MEDIUM: "#0ea5e9",
  LOW: "#10b981",
};

const PRIORITY_COLORS = {
  CRITICAL: "#dc2626",
  HIGH: "#f59e0b",
  EXPIRY: "#0ea5e9",
};

const RISK_ORDER = { CRITICAL: 0, HIGH: 1, MEDIUM: 2, LOW: 3 };

function worstRiskByFacility(predictions) {
  const worst = {};
  for (const prediction of predictions) {
    const current = worst[prediction.facility_id];
    if (!current || RISK_ORDER[prediction.risk_level] < RISK_ORDER[current]) {
      worst[prediction.facility_id] = prediction.risk_level;
    }
  }
  return worst;
}

function bearingDegrees(from, to) {
  const toRad = (value) => (value * Math.PI) / 180;
  const deltaLng = toRad(to.longitude - from.longitude);
  const lat1 = toRad(from.latitude);
  const lat2 = toRad(to.latitude);
  const y = Math.sin(deltaLng) * Math.cos(lat2);
  const x =
    Math.cos(lat1) * Math.sin(lat2) - Math.sin(lat1) * Math.cos(lat2) * Math.cos(deltaLng);
  return (Math.atan2(y, x) * 180) / Math.PI;
}

export default function TransferMap({ facilities, predictions, transfers }) {
  const containerRef = useRef(null);
  const mapRef = useRef(null);
  const layerRef = useRef(null);
  const fittedRef = useRef(false);
  const [ready, setReady] = useState(false);
  const [tilesOk, setTilesOk] = useState(true);

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return undefined;

    const map = L.map(containerRef.current, {
      center: [12.9716, 77.5946],
      zoom: 11,
      scrollWheelZoom: false,
      worldCopyJump: true,
    });

    const tiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    });
    // Tiles are optional decoration: markers and transfer lines are drawn as
    // vectors on top of the map pane and stay visible when tiles cannot load.
    tiles.on("tileerror", () => setTilesOk(false));
    tiles.on("tileload", () => setTilesOk(true));
    tiles.addTo(map);

    layerRef.current = L.layerGroup().addTo(map);
    mapRef.current = map;
    setReady(true);

    return () => {
      map.remove();
      mapRef.current = null;
      layerRef.current = null;
      fittedRef.current = false;
      setReady(false);
    };
  }, []);

  useEffect(() => {
    if (!ready || !mapRef.current || !layerRef.current) return;

    const map = mapRef.current;
    const layers = layerRef.current;
    layers.clearLayers();

    const byId = new Map(facilities.map((facility) => [facility.id, facility]));
    const worst = worstRiskByFacility(predictions);

    for (const facility of facilities) {
      const risk = worst[facility.id] ?? "LOW";
      const marker = L.circleMarker([facility.latitude, facility.longitude], {
        radius: risk === "CRITICAL" ? 11 : 9,
        color: "#ffffff",
        weight: 2,
        fillColor: RISK_COLORS[risk],
        fillOpacity: 0.95,
      });
      marker.bindTooltip(
        `<strong>${facility.name}</strong><br/>Worst risk: ${risk}<br/>${facility.beds} beds`,
        { direction: "top", offset: [0, -6] }
      );
      marker.addTo(layers);
    }

    for (const transfer of transfers) {
      if (transfer.status !== "PENDING_APPROVAL") continue;
      const from = byId.get(transfer.from_facility_id);
      const to = byId.get(transfer.to_facility_id);
      if (!from || !to) continue;

      const color = PRIORITY_COLORS[transfer.priority] ?? "#15806b";
      const line = L.polyline(
        [
          [from.latitude, from.longitude],
          [to.latitude, to.longitude],
        ],
        { color, weight: 3, opacity: 1, dashArray: "7 5" }
      );
      line.bindTooltip(
        `${transfer.quantity} × ${transfer.medicine} · ${transfer.distance_km} km · ${transfer.priority}`,
        { sticky: true }
      );
      line.addTo(layers);
      // Circles and lines share a pane; keep each route above the dots so
      // short hops between clustered facilities remain visible.
      line.bringToFront();

      const mid = [
        from.latitude + (to.latitude - from.latitude) * 0.58,
        from.longitude + (to.longitude - from.longitude) * 0.58,
      ];
      const angle = bearingDegrees(from, to);
      L.marker(mid, {
        interactive: false,
        icon: L.divIcon({
          className: "transfer-arrow",
          html: `<span style="display:block;transform:rotate(${angle}deg);color:${color};font-size:15px;line-height:15px;font-weight:700;">&#9650;</span>`,
          iconSize: [15, 15],
          iconAnchor: [7, 7],
        }),
      }).addTo(layers);
    }

    if (!fittedRef.current && facilities.length > 0) {
      const bounds = L.latLngBounds(
        facilities.map((facility) => [facility.latitude, facility.longitude])
      );
      map.fitBounds(bounds.pad(0.12));
      fittedRef.current = true;
    }
  }, [ready, facilities, predictions, transfers]);

  const pending = transfers.filter((transfer) => transfer.status === "PENDING_APPROVAL");

  return (
    <section className="card overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-4">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">Network map</h3>
          <p className="text-xs text-slate-500">
            Markers are coloured by each facility&apos;s worst risk; dashed lines are proposed transfers.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone="red">Critical</Badge>
          <Badge tone="amber">High</Badge>
          <Badge tone="sky">Medium</Badge>
          <Badge tone="green">Low</Badge>
          <Badge tone="slate">{fmtInt(pending.length)} routes</Badge>
        </div>
      </div>

      <div className="relative isolate">
        <div ref={containerRef} className="map-canvas h-[360px] w-full bg-slate-100" />
        {!tilesOk ? (
          <p className="pointer-events-none absolute bottom-3 left-3 z-[500] rounded-lg bg-white/95 px-3 py-1.5 text-xs font-medium text-slate-600 shadow">
            Map tiles unreachable — facility markers and transfer lines are still live.
          </p>
        ) : null}
      </div>
    </section>
  );
}
