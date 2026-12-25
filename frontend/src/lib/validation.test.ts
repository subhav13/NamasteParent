import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { Parent } from "./types";
import {
  initialParentForm,
  phoneError,
  toParentPayload,
  toParentUpdate,
  validateParentForm,
} from "./validation";

const parent: Parent = {
  id: "p1",
  name: "Asha",
  phone_number: "+919999900001",
  child_name: "Ravi",
  medical_context: "Likes gardening.",
  takes_medications: false,
  medicines_confirmed: false,
  daily_call_time: "09:00:00",
  timezone: "Asia/Kolkata",
  language: "ta-IN",
};

describe("phone numbers", () => {
  it("accepts E.164 with spacing and rejects the rest", () => {
    assert.equal(phoneError("+91 99999-00001"), null);
    assert.equal(phoneError("+44 7700 900000"), null);
    assert.ok(phoneError("9999900001"));
    assert.ok(phoneError("+91"));
    assert.ok(phoneError("+9199999000012"));
  });
});

describe("parent form", () => {
  it("requires consent and the basics for a new parent", () => {
    const errors = validateParentForm(initialParentForm());
    assert.deepEqual(Object.keys(errors).sort(), ["childName", "consent", "name", "phone"]);
  });

  it("rejects times outside the calling window", () => {
    const values = { ...initialParentForm(parent), callTime: "06:30" };
    assert.ok(validateParentForm(values, parent).callTime);
  });

  it("builds a create payload with consent", () => {
    const payload = toParentPayload({
      ...initialParentForm(),
      name: " Asha ",
      childName: "Ravi",
      phone: "+91 99999 00001",
      consent: true,
    });
    assert.equal(payload.name, "Asha");
    assert.equal(payload.phone_number, "+919999900001");
    assert.equal(payload.timezone, "Asia/Kolkata");
    assert.equal(payload.call_frequency, "daily");
    assert.equal(payload.language, "hi-IN");
    assert.equal(payload.consent_confirmed, true);
  });

  it("sends nothing for an unchanged edit", () => {
    const values = initialParentForm(parent);
    assert.equal(values.notes, "Likes gardening.");
    assert.equal(values.callTime, "09:00");
    assert.deepEqual(validateParentForm(values, parent), {});
    assert.deepEqual(toParentUpdate(values, parent), {});
  });

  it("sends the language only when it changes", () => {
    const values = initialParentForm(parent);
    assert.equal(values.language, "ta-IN");
    assert.deepEqual(toParentUpdate({ ...values, language: "bn-IN" }, parent), { language: "bn-IN" });
  });

  it("asks for consent again when the phone changes", () => {
    const values = { ...initialParentForm(parent), phone: "+919999900002" };
    assert.ok(validateParentForm(values, parent).consent);
    assert.deepEqual(toParentUpdate({ ...values, consent: true }, parent), {
      phone_number: "+919999900002",
      consent_confirmed: true,
    });
  });
});
