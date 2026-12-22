"use client";

import { useEffect, useState } from "react";

/** Footer year — read during mount so prerender never sees `new Date()`. */
export function Year() {
  const [year, setYear] = useState("2026");
  useEffect(() => {
    setTimeout(() => setYear(String(new Date().getFullYear())), 0);
  }, []);
  return <>{year}</>;
}
