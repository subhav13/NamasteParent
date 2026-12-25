import type { Metadata } from "next";
import { Brand } from "@/components/BrandLogo";
import { styles } from "@/components/ui/styles";

export const metadata: Metadata = { title: "Privacy" };

const SECTIONS = [
  {
    title: "What the app stores",
    text: "Your account email and any profile details you add, including the language you read in. For each family member: name, phone number, the name they know you by, your notes, medicine preference, language, call time and time zone. For each call: its status, transcript, summary, check-in details such as meals, medicines, mood, sleep and concerns, translations of the summary and worries, a rolling memory used in later calls, and a link to the recording when one exists. A daily count of characters translated is kept to limit costs.",
  },
  {
    title: "Which services process it",
    text: "Sign-in details and everything listed above are kept in a database run by whoever hosts this copy: a file on their computer, or a Cloudflare D1 database in their account. Passwords are stored only as salted hashes. Piopiy places the phone call and keeps recordings. Sarvam turns speech into text, generates replies, speaks them and translates: check-in notes into your reading language, and whatever you type to have said in their language. What you type there is not stored by this app. If the person running this copy switches to the fallback voice provider, Google Gemini processes the call instead. Each service has its own terms.",
  },
  {
    title: "Consent",
    text: "Only add people who have agreed to receive these calls, and tell them the call is made by an AI and what you will be able to read afterwards.",
  },
  {
    title: "Deleting",
    text: "You can delete a recording, a family member or your whole account from the dashboard. Deleting your account removes it from this app's database, along with your family members, their call records and notes. Deleting one family member stops their calls and hides them, but their records stay in the database, marked as deleted. Neither removes what the services above keep. Ask whoever runs this copy if you need those erased.",
  },
  {
    title: "Who is responsible",
    text: "This is open-source software. Whoever hosts a copy of it controls the data in that copy and is responsible for it, including following the laws that apply to them.",
  },
];

export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-2xl px-4 pb-12">
      <header className="py-4">
        <Brand />
      </header>
      <main className={`${styles.card} space-y-5`}>
        <h1 className="text-2xl font-extrabold text-brand-navy">Privacy</h1>
        {SECTIONS.map((section) => (
          <section key={section.title}>
            <h2 className="font-extrabold text-brand-navy">{section.title}</h2>
            <p className="mt-1 text-sm leading-relaxed text-slate-700">{section.text}</p>
          </section>
        ))}
      </main>
    </div>
  );
}
