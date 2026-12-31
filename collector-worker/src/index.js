/**
 * Gırgır — Write-Only Community Training Data & Feedback Collector (Cloudflare Worker + R2)
 *
 * Routes:
 * - POST /upload    -> Stores scrubbed (before.jpg, mask.png, after.jpg, meta.json) in private R2 quarantine/
 *                      and optionally records non-anonymous contributor display names in public/contributors.json
 * - GET  /thanks    -> Returns ONLY the public/contributors.json thank-you name list (never exposes photos!)
 * - POST /feedback  -> Stores user feedback (+ optional scrubbed photo/mask) in private R2 feedback/,
 *                      appends a structured row to your Google Sheet (Option 2),
 *                      and optionally pings your phone via Telegram or Discord (Option 1)!
 *
 * Optional Cloudflare Secrets (set via `npx wrangler secret put <NAME>`):
 * - GOOGLE_SHEETS_WEBHOOK_URL  (Google Apps Script Web App URL — see google_sheets_webhook.gs)
 * - TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID  (instant Telegram phone ping)
 * - DISCORD_WEBHOOK_URL                    (instant Discord ping)
 */

const CORS_HEADERS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Allow-Headers": "Content-Type",
};

const CONTRIBUTORS_KEY = "public/contributors.json";
const MAX_CONTRIBUTORS = 500;

// Short-lived in-isolate caches reduce R2 Class A list() calls under spam bursts
const CACHE_TTL_MS = 30_000;
let bucketCache = { ts: 0, bytes: 0, objects: 0 };
let dailyCache = {
  uploadDay: "",
  uploadCount: 0,
  uploadTs: 0,
  fbDay: "",
  fbCount: 0,
  fbTs: 0,
};

function safeSheetText(val, maxLen) {
  const s = String(val || "").trim().slice(0, maxLen);
  // Neutralize spreadsheet formula injection (=, +, -, @)
  return /^[=+\-@]/.test(s) ? `'${s}` : s;
}

function sanitizeContributorName(raw) {
  let s = String(raw || "")
    .replace(/[\u0000-\u001f\u007f<>`"]/g, " ")
    .replace(/https?:\/\/\S+/gi, "")
    .replace(/\bwww\.\S+/gi, "")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, 60);
  return s.length >= 2 ? s : "";
}

async function recordCreditedContributor(bucket, displayName) {
  const clean = sanitizeContributorName(displayName);
  if (!clean) return;
  try {
    let list = [];
    const existing = await bucket.get(CONTRIBUTORS_KEY);
    if (existing) {
      const parsed = await existing.json().catch(() => null);
      if (Array.isArray(parsed?.contributors)) {
        list = parsed.contributors;
      }
    }
    const nowUtc = new Date().toISOString();
    const needle = clean.toLowerCase();
    const found = list.find((c) => String(c?.name || "").toLowerCase() === needle);
    if (found) {
      found.count = Number(found.count || 1) + 1;
      found.last_utc = nowUtc;
    } else if (list.length < MAX_CONTRIBUTORS) {
      list.push({ name: clean, count: 1, first_utc: nowUtc, last_utc: nowUtc });
    } else {
      return;
    }
    const payload = JSON.stringify({ updated_utc: nowUtc, contributors: list }, null, 2);
    await bucket.put(CONTRIBUTORS_KEY, payload, {
      httpMetadata: { contentType: "application/json" },
    });
  } catch {
    // Never fail an accepted photo upload if contributor list update hits a transient error
  }
}

async function handleGetThanks(env) {
  try {
    const obj = await env.SUBMISSIONS_BUCKET.get(CONTRIBUTORS_KEY);
    if (!obj) {
      return new Response(JSON.stringify({ contributors: [], updated_utc: null }), {
        status: 200,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "public, max-age=120",
          ...CORS_HEADERS,
        },
      });
    }
    const parsed = await obj.json().catch(() => ({ contributors: [] }));
    const cleanList = (Array.isArray(parsed?.contributors) ? parsed.contributors : [])
      .map((c) => ({
        name: sanitizeContributorName(c?.name),
        count: Math.max(1, Number(c?.count || 1)),
      }))
      .filter((c) => c.name);
    return new Response(
      JSON.stringify({ contributors: cleanList, updated_utc: parsed?.updated_utc || null }),
      {
        status: 200,
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "public, max-age=120",
          ...CORS_HEADERS,
        },
      }
    );
  } catch {
    return jsonResponse({ contributors: [], updated_utc: null }, 200);
  }
}

async function getDailyBundleCount(bucket, rootPrefix, day, kind) {
  const now = Date.now();
  if (kind === "upload" && dailyCache.uploadDay === day && now - dailyCache.uploadTs < CACHE_TTL_MS) {
    return dailyCache.uploadCount;
  }
  if (kind === "feedback" && dailyCache.fbDay === day && now - dailyCache.fbTs < CACHE_TTL_MS) {
    return dailyCache.fbCount;
  }

  let count = 0;
  let cursor;
  for (let page = 0; page < 5; page++) {
    const listed = await bucket.list({
      prefix: `${rootPrefix}/${day}/`,
      delimiter: "/",
      limit: 1000,
      cursor,
    });
    count += (listed.delimitedPrefixes || []).length;
    if (!listed.truncated || !listed.cursor) break;
    cursor = listed.cursor;
  }

  if (kind === "upload") {
    dailyCache.uploadDay = day;
    dailyCache.uploadCount = count;
    dailyCache.uploadTs = now;
  } else {
    dailyCache.fbDay = day;
    dailyCache.fbCount = count;
    dailyCache.fbTs = now;
  }
  return count;
}

async function getBucketUsage(bucket) {
  const now = Date.now();
  if (now - bucketCache.ts < CACHE_TTL_MS) {
    return { bytes: bucketCache.bytes, objects: bucketCache.objects };
  }

  let bytes = 0;
  let objects = 0;
  let cursor;
  for (let page = 0; page < 20; page++) {
    const listed = await bucket.list({ limit: 1000, cursor });
    for (const obj of listed.objects || []) {
      bytes += Number(obj.size || 0);
      objects += 1;
    }
    if (!listed.truncated || !listed.cursor) break;
    cursor = listed.cursor;
  }

  bucketCache = { ts: now, bytes, objects };
  return { bytes, objects };
}

async function enforceFreeTierLimits(env, { kind, day, incomingBytes, incomingObjects }) {
  const maxDaily =
    kind === "upload"
      ? parseInt(env.MAX_DAILY_UPLOADS || "60", 10)
      : parseInt(env.MAX_DAILY_FEEDBACK || "25", 10);
  const maxBucketBytes = parseInt(env.MAX_BUCKET_BYTES || "8589934592", 10);
  const maxBucketObjects = parseInt(env.MAX_BUCKET_OBJECTS || "15000", 10);

  const rootPrefix = kind === "upload" ? "quarantine" : "feedback";
  const todayCount = await getDailyBundleCount(env.SUBMISSIONS_BUCKET, rootPrefix, day, kind);
  if (todayCount >= maxDaily) {
    return jsonResponse(
      { error: "Daily community quota reached — please try again tomorrow." },
      429
    );
  }

  const usage = await getBucketUsage(env.SUBMISSIONS_BUCKET);
  if (usage.bytes + incomingBytes > maxBucketBytes || usage.objects + incomingObjects > maxBucketObjects) {
    return jsonResponse(
      { error: "Storage safety cap reached (free-tier protection). Please try again later." },
      507
    );
  }

  return null;
}

function noteSuccessfulWrite(kind, day, writtenBytes, writtenObjects) {
  bucketCache.bytes += writtenBytes;
  bucketCache.objects += writtenObjects;
  if (kind === "upload" && dailyCache.uploadDay === day) {
    dailyCache.uploadCount += 1;
  } else if (kind === "feedback" && dailyCache.fbDay === day) {
    dailyCache.fbCount += 1;
  }
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...CORS_HEADERS },
  });
}

function isJpeg(bytes) {
  return bytes.length > 4 && bytes[0] === 0xff && bytes[1] === 0xd8 && bytes[2] === 0xff;
}

function isPng(bytes) {
  return (
    bytes.length > 8 &&
    bytes[0] === 0x89 &&
    bytes[1] === 0x50 &&
    bytes[2] === 0x4e &&
    bytes[3] === 0x47
  );
}

async function notifyIntegrations(env, summary) {
  const tasks = [];

  // 1. Append clean row to Google Sheet (Option 2 evaluation spreadsheet)
  if (env.GOOGLE_SHEETS_WEBHOOK_URL) {
    tasks.push(
      fetch(env.GOOGLE_SHEETS_WEBHOOK_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(summary),
      }).catch(() => {})
    );
  }

  // 2. Instant Telegram notification (Option 1)
  if (env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID) {
    const text =
      `Gırgır Feedback [${summary.category}]\n` +
      `Version: ${summary.app_version} (${summary.os})\n` +
      `Photo attached: ${summary.has_photo ? "Yes" : "No"}\n` +
      (summary.contact ? `Contact: ${summary.contact}\n` : "") +
      `\n${summary.message}`;
    tasks.push(
      fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: env.TELEGRAM_CHAT_ID, text }),
      }).catch(() => {})
    );
  }

  // 3. Instant Discord Webhook notification (Option 1)
  if (env.DISCORD_WEBHOOK_URL) {
    const content =
      `**Gırgır Feedback** \`${summary.category}\` · v${summary.app_version} (${summary.os})` +
      (summary.has_photo ? " · 📷 Photo attached" : "") +
      (summary.contact ? `\n**Contact:** ${summary.contact}` : "") +
      `\n>>> ${summary.message}`;
    tasks.push(
      fetch(env.DISCORD_WEBHOOK_URL, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ content }),
      }).catch(() => {})
    );
  }

  await Promise.all(tasks);
}

async function handleTrainingUpload(request, env, maxBytes) {
  let form;
  try {
    form = await request.formData();
  } catch {
    return jsonResponse({ error: "Expected multipart/form-data" }, 400);
  }

  const beforeFile = form.get("before");
  const maskFile = form.get("mask");
  const afterFile = form.get("after");
  const metaRaw = form.get("meta");

  if (!(beforeFile instanceof File) || !(maskFile instanceof File) || typeof metaRaw !== "string") {
    return jsonResponse({ error: "Missing required fields: before, mask, meta" }, 400);
  }

  let meta;
  try {
    meta = JSON.parse(metaRaw);
  } catch {
    return jsonResponse({ error: "Invalid meta JSON" }, 400);
  }

  if (!meta?.consent?.accepted) {
    return jsonResponse({ error: "Explicit training consent is required" }, 400);
  }

  const beforeBytes = new Uint8Array(await beforeFile.arrayBuffer());
  const maskBytes = new Uint8Array(await maskFile.arrayBuffer());
  const afterBytes = afterFile instanceof File ? new Uint8Array(await afterFile.arrayBuffer()) : null;

  // Optional per-pass masks and intermediate results (pass_01_mask.png, pass_01_after.jpg, ...)
  const extraEntries = [];
  let extraBytesTotal = 0;
  for (const [key, val] of form.entries()) {
    const m = /^pass_(\d{2})_(mask|after)$/.exec(key);
    if (!m || !(val instanceof File)) continue;
    const passNum = parseInt(m[1], 10);
    if (passNum < 1 || passNum > 8) continue;
    const kind = m[2];
    const bytes = new Uint8Array(await val.arrayBuffer());
    if (kind === "mask") {
      if (!isPng(bytes)) return jsonResponse({ error: `${key} must be a valid PNG` }, 400);
      extraEntries.push({ filename: `${key}.png`, contentType: "image/png", bytes });
    } else {
      if (!isJpeg(bytes)) return jsonResponse({ error: `${key} must be a valid JPEG` }, 400);
      extraEntries.push({ filename: `${key}.jpg`, contentType: "image/jpeg", bytes });
    }
    extraBytesTotal += bytes.length;
  }

  const totalSize = beforeBytes.length + maskBytes.length + (afterBytes ? afterBytes.length : 0) + extraBytesTotal;
  if (totalSize > maxBytes) {
    return jsonResponse({ error: `Decoded files exceed ${Math.round(maxBytes / 1048576)} MB limit` }, 413);
  }
  if (!isJpeg(beforeBytes)) return jsonResponse({ error: "before must be a valid JPEG" }, 400);
  if (!isPng(maskBytes)) return jsonResponse({ error: "mask must be a valid PNG" }, 400);
  if (afterBytes && !isJpeg(afterBytes)) return jsonResponse({ error: "after must be a valid JPEG" }, 400);

  const id = crypto.randomUUID().replace(/-/g, "");
  const day = new Date().toISOString().slice(0, 10);
  const incomingObjects = (afterBytes ? 4 : 3) + extraEntries.length;

  const limitResp = await enforceFreeTierLimits(env, {
    kind: "upload",
    day,
    incomingBytes: totalSize + metaRaw.length,
    incomingObjects,
  });
  if (limitResp) return limitResp;

  const prefix = `quarantine/${day}/${id}`;

  const storedMeta = {
    ...meta,
    server_received_utc: new Date().toISOString(),
    stored_id: id,
  };

  const metaJson = JSON.stringify(storedMeta, null, 2);
  const writes = [
    env.SUBMISSIONS_BUCKET.put(`${prefix}/before.jpg`, beforeBytes, {
      httpMetadata: { contentType: "image/jpeg" },
    }),
    env.SUBMISSIONS_BUCKET.put(`${prefix}/mask.png`, maskBytes, {
      httpMetadata: { contentType: "image/png" },
    }),
    env.SUBMISSIONS_BUCKET.put(`${prefix}/meta.json`, metaJson, {
      httpMetadata: { contentType: "application/json" },
    }),
  ];
  if (afterBytes) {
    writes.push(
      env.SUBMISSIONS_BUCKET.put(`${prefix}/after.jpg`, afterBytes, {
        httpMetadata: { contentType: "image/jpeg" },
      })
    );
  }
  for (const extra of extraEntries) {
    writes.push(
      env.SUBMISSIONS_BUCKET.put(`${prefix}/${extra.filename}`, extra.bytes, {
        httpMetadata: { contentType: extra.contentType },
      })
    );
  }

  await Promise.all(writes);
  noteSuccessfulWrite("upload", day, totalSize + metaJson.length, incomingObjects);

  // If photographer opted into keeping their name & being credited, update the public Thanks list
  if (meta?.contributor?.anonymous === false && meta?.contributor?.display_name) {
    await recordCreditedContributor(env.SUBMISSIONS_BUCKET, meta.contributor.display_name);
  }

  return jsonResponse({ status: "accepted", id, bytes: totalSize, extra_files: extraEntries.length });
}

async function handleFeedback(request, env, ctx, maxBytes) {
  const ctype = (request.headers.get("Content-Type") || "").toLowerCase();
  let fb = null;
  let beforeBytes = null;
  let maskBytes = null;
  let afterBytes = null;

  if (ctype.includes("multipart/form-data")) {
    let form;
    try {
      form = await request.formData();
    } catch {
      return jsonResponse({ error: "Invalid multipart form" }, 400);
    }
    const raw = form.get("feedback");
    if (typeof raw !== "string") return jsonResponse({ error: "Missing feedback field" }, 400);
    try {
      fb = JSON.parse(raw);
    } catch {
      return jsonResponse({ error: "Invalid feedback JSON" }, 400);
    }
    const bf = form.get("before");
    const mf = form.get("mask");
    const af = form.get("after");
    if (bf instanceof File) beforeBytes = new Uint8Array(await bf.arrayBuffer());
    if (mf instanceof File) maskBytes = new Uint8Array(await mf.arrayBuffer());
    if (af instanceof File) afterBytes = new Uint8Array(await af.arrayBuffer());

    const totalSize =
      (beforeBytes?.length || 0) + (maskBytes?.length || 0) + (afterBytes?.length || 0);
    if (totalSize > maxBytes) {
      return jsonResponse({ error: `Attachment exceeds ${Math.round(maxBytes / 1048576)} MB` }, 413);
    }
    if (beforeBytes && !isJpeg(beforeBytes)) return jsonResponse({ error: "Invalid before JPEG" }, 400);
    if (maskBytes && !isPng(maskBytes)) return jsonResponse({ error: "Invalid mask PNG" }, 400);
    if (afterBytes && !isJpeg(afterBytes)) return jsonResponse({ error: "Invalid after JPEG" }, 400);
  } else {
    try {
      fb = await request.json();
    } catch {
      return jsonResponse({ error: "Invalid JSON body" }, 400);
    }
  }

  const message = String(fb?.message || "").trim().slice(0, 2000);
  if (message.length < 3) {
    return jsonResponse({ error: "Feedback message too short" }, 400);
  }

  const id = crypto.randomUUID().replace(/-/g, "");
  const receivedUtc = new Date().toISOString();
  const day = receivedUtc.slice(0, 10);
  const stored = { ...fb, stored_id: id, server_received_utc: receivedUtc };
  const storedJson = JSON.stringify(stored, null, 2);
  const incomingBytes =
    storedJson.length +
    (beforeBytes?.length || 0) +
    (maskBytes?.length || 0) +
    (afterBytes?.length || 0);
  const incomingObjects = 1 + (beforeBytes ? 1 : 0) + (maskBytes ? 1 : 0) + (afterBytes ? 1 : 0);

  const limitResp = await enforceFreeTierLimits(env, {
    kind: "feedback",
    day,
    incomingBytes,
    incomingObjects,
  });
  if (limitResp) return limitResp;

  const prefix = `feedback/${day}/${id}`;

  const writes = [
    env.SUBMISSIONS_BUCKET.put(`${prefix}/feedback.json`, storedJson, {
      httpMetadata: { contentType: "application/json" },
    }),
  ];
  if (beforeBytes) {
    writes.push(
      env.SUBMISSIONS_BUCKET.put(`${prefix}/before.jpg`, beforeBytes, {
        httpMetadata: { contentType: "image/jpeg" },
      })
    );
  }
  if (maskBytes) {
    writes.push(
      env.SUBMISSIONS_BUCKET.put(`${prefix}/mask.png`, maskBytes, {
        httpMetadata: { contentType: "image/png" },
      })
    );
  }
  if (afterBytes) {
    writes.push(
      env.SUBMISSIONS_BUCKET.put(`${prefix}/after.jpg`, afterBytes, {
        httpMetadata: { contentType: "image/jpeg" },
      })
    );
  }

  await Promise.all(writes);
  noteSuccessfulWrite("feedback", day, incomingBytes, incomingObjects);

  const diag = fb?.diagnostics || {};
  const summary = {
    received_utc: receivedUtc,
    id,
    r2_path: prefix,
    category: safeSheetText(fb?.category || "general", 32),
    message: safeSheetText(message, 2000),
    contact: safeSheetText(fb?.contact || "", 120),
    app_version: safeSheetText(diag.app_version || "", 24),
    os: safeSheetText(diag.os || "", 64),
    lang: safeSheetText(diag.lang || "", 12),
    healer: safeSheetText(diag.healer || "", 32),
    has_photo: Boolean(beforeBytes),
  };

  if (ctx?.waitUntil) {
    ctx.waitUntil(notifyIntegrations(env, summary));
  } else {
    await notifyIntegrations(env, summary);
  }

  return jsonResponse({ status: "accepted", id });
}

export default {
  async fetch(request, env, ctx) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: CORS_HEADERS });
    }

    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/thanks") {
      return handleGetThanks(env);
    }

    const maxBytes = parseInt(env.MAX_UPLOAD_BYTES || "10485760", 10);
    const contentLength = parseInt(request.headers.get("Content-Length") || "0", 10);
    if (contentLength > maxBytes) {
      return jsonResponse({ error: `Payload too large (max ${Math.round(maxBytes / 1048576)} MB)` }, 413);
    }

    if (request.method === "POST" && url.pathname === "/upload") {
      return handleTrainingUpload(request, env, maxBytes);
    }
    if (request.method === "POST" && url.pathname === "/feedback") {
      return handleFeedback(request, env, ctx, maxBytes);
    }
    return jsonResponse({ error: "Not found" }, 404);
  },
};
