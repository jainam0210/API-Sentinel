import { useEffect, type RefObject } from 'react'
import { describeDetail, HttpError, type ErrorDetail } from './api/client'

/**
 * Splits a refused request into messages for single fields and the error that is left for
 * the whole form. `place` names the field a detail belongs to, or nothing when the form
 * does not show that field.
 */
export function splitErrors(error: unknown, place: (detail: ErrorDetail) => string | undefined): {
  fields: Record<string, string>; form: unknown
} {
  if (!(error instanceof HttpError) || !error.details.length) return { fields: {}, form: error }
  const fields: Record<string, string> = {}
  const rest: string[] = []
  for (const detail of error.details) {
    const field = place(detail)
    if (field) fields[field] = fields[field] ? `${fields[field]} ${detail.msg}` : detail.msg
    else rest.push(describeDetail(detail))
  }
  // The refused field can be off screen, so the form always says that something was refused.
  if (Object.keys(fields).length) rest.unshift('The server refused the marked fields. Correct them and try again.')
  return { fields, form: new Error(rest.join('\n')) }
}

/** The last part of a location, such as `base_url` for body → target → base_url. */
export const lastPart = ({ loc }: ErrorDetail) => loc.at(-1) ?? ''

/** Uses the last part of the location as the field name when the form has such a field. */
export const placeIn = (names: readonly string[]) => (detail: ErrorDetail) =>
  names.includes(lastPart(detail)) ? lastPart(detail) : undefined

/** Moves focus to the first refused field after a response, so it is in view. */
export function useFocusRefused(form: RefObject<HTMLFormElement | null>, error: unknown) {
  useEffect(() => {
    if (error instanceof HttpError && error.details.length) {
      form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
    }
  }, [form, error])
}
