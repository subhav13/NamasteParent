/** Where the code is, and whether this build of the dashboard has a server to talk to. */

export const REPOSITORY_URL = "https://github.com/subhav13/NamasteParent";

/**
 * Read when the dashboard is built. A build without it can show the demo and nothing else, so it
 * offers no sign-in: there is no form that cannot work (#24).
 */
export const HAS_SERVER = Boolean(process.env.NEXT_PUBLIC_API_URL);

export const RUN_YOUR_OWN = `${REPOSITORY_URL}#run-it`;
