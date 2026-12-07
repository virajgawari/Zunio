"use client";

import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";

interface Props {
  latitude: number | null;
  longitude: number | null;
  onPick: (lat: number, lon: number) => void;
}

const DEFAULT_CENTER: [number, number] = [20.5937, 78.9629]; // India

/** Owner-only OpenStreetMap picker: click the map or drag the pin. Leaflet is loaded lazily. */
export function LocationPicker({ latitude, longitude, onPick }: Props) {
  const host = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<import("leaflet").Map | null>(null);
  const markerRef = useRef<import("leaflet").Marker | null>(null);
  const placeRef = useRef<((lat: number, lon: number) => void) | null>(null);
  const pickRef = useRef(onPick);
  useEffect(() => {
    pickRef.current = onPick;
  });

  useEffect(() => {
    let cancelled = false;
    (async () => {
      const L = (await import("leaflet")).default;
      if (cancelled || !host.current || mapRef.current) return;
      const has = latitude != null && longitude != null;
      const map = L.map(host.current).setView(
        has ? [latitude, longitude] : DEFAULT_CENTER,
        has ? 16 : 4
      );
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "© OpenStreetMap contributors",
      }).addTo(map);
      const icon = L.divIcon({
        className: "",
        html: '<div style="width:18px;height:18px;border-radius:50%;background:#1B4332;border:3px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.5)"></div>',
        iconSize: [18, 18],
        iconAnchor: [9, 9],
      });
      const place = (lat: number, lon: number) => {
        if (markerRef.current) {
          markerRef.current.setLatLng([lat, lon]);
        } else {
          const m = L.marker([lat, lon], { icon, draggable: true }).addTo(map);
          m.on("dragend", () => {
            const p = m.getLatLng();
            pickRef.current(p.lat, p.lng);
          });
          markerRef.current = m;
        }
      };
      placeRef.current = place;
      if (has) place(latitude, longitude);
      map.on("click", (e) => {
        place(e.latlng.lat, e.latlng.lng);
        pickRef.current(e.latlng.lat, e.latlng.lng);
      });
      mapRef.current = map;
    })();
    return () => {
      cancelled = true;
      mapRef.current?.remove();
      mapRef.current = null;
      markerRef.current = null;
      placeRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Follow external changes (e.g. after geocoding the address).
  useEffect(() => {
    const map = mapRef.current;
    if (!map || latitude == null || longitude == null) return;
    map.setView([latitude, longitude], Math.max(map.getZoom(), 16));
    placeRef.current?.(latitude, longitude);
  }, [latitude, longitude]);

  return <div ref={host} className="relative z-0 isolate h-56 w-full rounded-xl border border-[#E6DFD5]" />;
}
