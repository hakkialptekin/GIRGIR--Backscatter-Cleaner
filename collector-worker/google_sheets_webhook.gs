/**
 * Gırgır — Free Google Sheets Feedback Logger (Google Apps Script)
 *
 * Setup (2 minutes, $0):
 * 1. Create a new Google Sheet named "Girgir Feedback".
 * 2. Click Extensions -> Apps Script, replace the code with this file, and Save.
 * 3. Click Deploy -> New deployment -> Type: Web app
 *    - Execute as: Me
 *    - Who has access: Anyone
 * 4. Copy the Web App URL (`https://script.google.com/macros/s/.../exec`).
 * 5. Either:
 *    - Add it to Cloudflare Worker: `npx wrangler secret put GOOGLE_SHEETS_WEBHOOK_URL`
 *      (recommended: gives you R2 photo storage + Google Sheet rows + Telegram/Discord pings!), OR
 *    - Use it directly as `BACKSCATTER_FEEDBACK_URL` in GitHub repo Variables (works without Cloudflare!).
 */

function doPost(e) {
  try {
    var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
    if (sheet.getLastRow() === 0) {
      sheet.appendRow([
        "Date (UTC)",
        "Status",
        "Category",
        "Message",
        "Contact",
        "App Version",
        "OS",
        "Lang",
        "Healer",
        "Has Photo",
        "R2 Path / ID"
      ]);
      sheet.setFrozenRows(1);
    }

    var data = JSON.parse(e.postData.contents);
    var diag = data.diagnostics || {};

    function safeCell(val, maxLen) {
      var s = String(val || "").trim().slice(0, maxLen || 2000);
      return /^[=+\-@]/.test(s) ? "'" + s : s;
    }

    sheet.appendRow([
      safeCell(data.received_utc || data.created_utc || new Date().toISOString(), 40),
      "Yeni",
      safeCell(data.category || "general", 32),
      safeCell(data.message || "", 2000),
      safeCell(data.contact || "", 120),
      safeCell(data.app_version || diag.app_version || "", 24),
      safeCell(data.os || diag.os || "", 64),
      safeCell(data.lang || diag.lang || "", 12),
      safeCell(data.healer || diag.healer || "", 32),
      data.has_photo || data.has_photo_attachment ? "Yes" : "No",
      safeCell(data.r2_path || data.id || data.feedback_id || "", 120)
    ]);

    return ContentService
      .createTextOutput(JSON.stringify({ status: "logged" }))
      .setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService
      .createTextOutput(JSON.stringify({ status: "error", error: String(err) }))
      .setMimeType(ContentService.MimeType.JSON);
  }
}
