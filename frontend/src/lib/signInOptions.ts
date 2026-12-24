/** Google sign-in needs setting up in Supabase, so it is offered only when switched on. */
export function googleSignInEnabled(
  flag: string | undefined = process.env.NEXT_PUBLIC_ENABLE_GOOGLE_SIGN_IN,
): boolean {
  return flag === "true";
}
