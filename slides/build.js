const pptxgen = require('pptxgenjs');
const pres = new pptxgen();
pres.layout = 'LAYOUT_WIDE'; // 13.33 x 7.5
pres.theme = { headFontFace: 'Calibri', bodyFontFace: 'Calibri' };
const s = pres.addSlide();
const DARK = '1F2A44';

function header(x, y, w, text, fill, align='center') {
  s.addShape(pres.shapes.RECTANGLE, { x, y, w, h: 0.42, fill: { color: fill }, line: { color: fill } });
  s.addText(text, { x, y, w, h: 0.42, isTextBox: true, fontSize: 17, bold: true, color: 'FFFFFF', align, valign: 'middle', margin: align==='left'?8:0 });
}
function box(x, y, w, h, border, items) {
  s.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: 'FFFFFF' }, line: { color: border, width: 1 } });
  const runs = [];
  items.forEach(([label, desc], i) => {
    const last = i === items.length - 1;
    runs.push({ text: label + ': ', options: { bold: true, bullet: { indent: 12 }, paraSpaceAfter: 2 } });
    runs.push({ text: desc, options: { breakLine: !last } });
  });
  s.addText(runs, { x: x + 0.08, y: y + 0.08, w: w - 0.16, h: h - 0.16, isTextBox: true, fontSize: 11, color: DARK, valign: 'top', margin: 2 });
}

const M = 0.4, GAP = 0.3, W = 13.333 - 2*M, CW = (W - GAP)/2, X2 = M + CW + GAP;

// Short description
header(M, 0.3, W, 'Short description', 'A6005E', 'left');
s.addShape(pres.shapes.RECTANGLE, { x: M, y: 0.72, w: W, h: 0.7, fill: { color: 'FFFFFF' }, line: { color: 'A6005E', width: 1 } });
s.addText([
  { text: 'Lab Mango', options: { bold: true } },
  { text: ' is an AI-powered, integrated lab management platform that centralizes assets, automates equipment booking, monitors lab resources in real time via IoT, and offers an AI chatbot assistant, turning historical data into insights for capacity planning, cost control and higher utilization.' }
], { x: M + 0.1, y: 0.72, w: W - 0.2, h: 0.7, isTextBox: true, fontSize: 14, color: DARK, valign: 'middle', margin: 2 });

// Row 1
const R1 = 1.6, H1 = 3.2;
header(M, R1, CW, 'Scope / Functionalities', '46166B');
box(M, R1 + 0.42, CW, H1, '46166B', [
  ['Centralized Asset Management', 'Unified asset records, lifecycle, and location tracking.'],
  ['Smart Booking & Resource Allocation', 'Equipment reservations, availability, and utilization tracking.'],
  ['Real-Time Lab Monitoring', 'IoT integration for equipment status, temperature, humidity, and power.'],
  ['Inventory & Procurement Management', 'Requisitions, purchasing, receiving, and inventory control.'],
  ['Finance & Cost Management', 'Purchase costs, budgets, depreciation, and asset lifecycle cost tracking.'],
  ['Service Desk & Maintenance', 'Service requests, fault tracking, repairs, and calibration scheduling.'],
  ['DCIM, Audit & Analytics', 'Visual room/rack layouts, audit trails, automated alerts, and utilization reports.'],
  ['AI Chatbot Assistant', 'Natural-language queries for bookings, equipment status, inventory, and reports.'],
]);
header(X2, R1, CW, 'Benefits', '9B82B5');
box(X2, R1 + 0.42, CW, H1, '9B82B5', [
  ['Single source of truth', 'One platform replaces scattered spreadsheets, emails and paper logs.'],
  ['Instant self-service', 'AI chatbot answers questions on availability, status and procedures 24/7.'],
  ['Higher equipment utilization', 'Fewer idle assets and no double-booking conflicts.'],
  ['Less downtime', 'Real-time alerts and preventive maintenance catch issues before failures.'],
  ['Cost control', 'Full visibility of purchase, depreciation and total cost of ownership; avoids duplicate buying.'],
  ['Audit-ready compliance', 'Traceable asset history, calibration records and audit trails on demand.'],
  ['Data-driven planning', 'Historical usage data supports capacity planning and investment decisions.'],
]);

// Row 2
const R2 = R1 + 0.42 + H1 + 0.22, H2 = 7.5 - 0.25 - R2 - 0.42;
header(M, R2, CW, 'Who Can Apply', '5BA8DD');
box(M, R2 + 0.42, CW, H2, '5BA8DD', [
  ['Lab types', 'R&D, test, QA/validation, hardware and university research labs.'],
  ['Lab Managers & Engineers', 'Book equipment, monitor lab conditions, track assets.'],
  ['Procurement, Finance & Maintenance', 'Manage purchasing, budgets, service and calibration.'],
  ['QA/Compliance & Management', 'Audits, KPIs and capacity/investment decisions.'],
]);
header(X2, R2, CW, 'Challenges', '17999A');
box(X2, R2 + 0.42, CW, H2, '17999A', [
  ['AI endpoint cost', 'Pay-per-token LLM API pricing rises with usage.'],
  ['Data privacy & security', 'Lab data sent to third-party AI/cloud; GDPR, data residency.'],
  ['IoT & cyber risk', 'Larger attack surface; inconsistent vendor device standards.'],
  ['Regulation & vendor lock-in', 'Regional standards (ISO 17025, GxP); reliance on AI providers.'],
]);

pres.writeFile({ fileName: __dirname + '/Lab_Mango_Overview.pptx' }).then(() => console.log('ok'));
