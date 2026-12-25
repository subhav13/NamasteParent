"use client";

import { useState, type FormEvent } from "react";
import { api } from "@/lib/api";
import type { Parent } from "@/lib/types";
import {
  initialParentForm,
  phoneChanged,
  toParentPayload,
  toParentUpdate,
  validateParentForm,
  type ParentFormErrors,
} from "@/lib/validation";
import { Dialog } from "../ui/Dialog";
import { ErrorNote } from "../ui/Feedback";
import { styles } from "../ui/styles";
import { ParentFormFields } from "./ParentFormFields";

interface Props {
  parent?: Parent;
  onClose: () => void;
  onSaved: (message: string) => void;
}

export function AddParentSlideOver({ parent, onClose, onSaved }: Props) {
  const [values, setValues] = useState(() => initialParentForm(parent));
  const [errors, setErrors] = useState<ParentFormErrors>({});
  const [submitError, setSubmitError] = useState("");
  const [saving, setSaving] = useState(false);
  const needsConsent = !parent || phoneChanged(values, parent);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const found = validateParentForm(values, parent);
    setErrors(found);
    if (Object.keys(found).length > 0) {
      const form = event.currentTarget;
      requestAnimationFrame(() => form.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus());
      return;
    }
    setSaving(true);
    setSubmitError("");
    try {
      if (parent) {
        const update = toParentUpdate(values, parent);
        if (Object.keys(update).length > 0) await api.updateParent(parent.id, update);
        onSaved("Changes saved.");
      } else {
        await api.createParent(toParentPayload(values));
        onSaved(`${values.name.trim()} has been added.`);
      }
    } catch (cause) {
      setSubmitError(cause instanceof Error ? cause.message : "Could not save. Please try again.");
      setSaving(false);
    }
  }

  return (
    <Dialog title={parent ? `Edit ${parent.name}` : "Add a parent"} onClose={onClose} side>
      <form onSubmit={submit} noValidate className="space-y-4">
        {!parent && (
          <p className="text-sm text-slate-600">
            A short daily check-in gives you something real to talk about when you call them.
          </p>
        )}
        <ParentFormFields
          values={values}
          errors={errors}
          editing={Boolean(parent)}
          needsConsent={needsConsent}
          onChange={(changes) => setValues((current) => ({ ...current, ...changes }))}
        />
        {submitError && <ErrorNote message={submitError} />}
        <div className="flex justify-end gap-2 pt-2">
          <button type="button" className={styles.secondary} onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className={styles.primary} disabled={saving}>
            {saving ? "Saving…" : parent ? "Save changes" : "Add parent"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
