import { describe, expect, it } from "vitest";
import { grounded } from "../lib/ai-extract";
import { extractFromText, merge } from "../lib/extract";
import { buildPlan, FormFieldSchema } from "../lib/map";
import { requestAllowed } from "../lib/request-guard";
import { decrypt, encrypt } from "../lib/store";
import { targetAllowed } from "../lib/target";
import { normalize, validateField } from "../lib/validate";

const field = (o: object) => FormFieldSchema.parse({ id: "x", type: "text", ...o });

describe("safety", () => {
  it("refuses government and unknown sites", () => {
    for (const url of ["https://mahadbt2.maharashtra.gov.in/", "https://MahaDBT.example.com", "https://x.nic.in/a", "https://uidai.gov.in.", "https://example.com", "file:///tmp/a.html"])
      expect(targetAllowed(url, "example.org"), url).toBe(false);
    expect(targetAllowed("http://localhost:3000/mock-portal/index.html")).toBe(true);
    expect(targetAllowed("https://mahadbt.gov.in/", "mahadbt.gov.in")).toBe(false);
  });
  it("blocks other websites from calling the API", () => {
    expect(requestAllowed("localhost:3000", null)).toBe(true);
    expect(requestAllowed("localhost:3000", "http://localhost:3000")).toBe(true);
    expect(requestAllowed("localhost:3000", "chrome-extension://abc")).toBe(true);
    expect(requestAllowed("localhost:3000", "https://evil.example")).toBe(false);
    expect(requestAllowed("evil.example", null)).toBe(false);
  });
  it("never plans a value for protected fields", async () => {
    const [p] = await buildPlan([field({ label: "Full name", type: "checkbox", protected: true })], { fullName: "A B" }, false);
    expect(p).toMatchObject({ status: "manual", value: "" });
  });
  it("only accepts AI values that are quoted from the document", () => {
    const doc = "Religion not stated\nCaste : Kunbi";
    expect(grounded(doc, "Caste : Kunbi", "Kunbi", "caste")).toBe(true);
    expect(grounded(doc, "Category: OBC", "OBC", "category")).toBe(false);
    expect(grounded(doc, "Caste : Kunbi", "Maratha", "caste")).toBe(false);
  });
});

describe("extraction and validation", () => {
  it("normalises Indian formats", () => {
    expect(normalize("dob", "14/08/2005")).toBe("2005-08-14");
    expect(normalize("annualIncome", "Rs. 1,80,000/-")).toBe("180000");
    expect(normalize("mobile", "+91 90000 00001")).toBe("9000000001");
  });
  it("catches a misread Aadhaar digit", () => {
    expect(validateField("aadhaar", "999999990019")).toBeNull();
    expect(validateField("aadhaar", "999999990018")).toMatch(/checksum/);
  });
  it("reads labelled values even when OCR drops spaces", () => {
    const found = extractFromText({ name: "a.png", text: "DateofBirth:14/08/2005\nAadhaarNo:999999990019" });
    expect(found.map((f) => f.value)).toEqual(["2005-08-14", "999999990019"]);
  });
  it("reports disagreements between documents", () => {
    const docs = [{ name: "a", text: "Name: Asha Ramesh Patil" }, { name: "b", text: "Name: Aasha Ramesh Patil" }];
    expect(merge(docs.flatMap(extractFromText)).conflicts[0].key).toBe("fullName");
  });
  it("keeps HSC and SSC apart by section", async () => {
    const plan = await buildPlan([field({ label: "Percentage", section: "HSC (12th) details" })], { hscPercentage: "81", sscPercentage: "88" }, false);
    expect(plan[0]).toMatchObject({ key: "hscPercentage", value: "81" });
  });
  it("encrypts sensitive values", () => {
    process.env.DATA_ENCRYPTION_KEY = "ab".repeat(32);
    const secret = encrypt("999999990019");
    expect(secret).not.toContain("999999990019");
    expect(decrypt(secret)).toBe("999999990019");
  });
});
