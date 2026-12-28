import type { Metadata } from "next";
import { Brand } from "@/components/BrandLogo";
import { styles } from "@/components/ui/styles";

export const metadata: Metadata = { title: "Privacy" };

const SECTIONS = [
  {
    title: "What the app stores",
    text: "Your account email and any profile details you add, including the language you read in. For each family member: name, phone number, the name they know you by, your notes, medicine preference, language, call time and time zone, and how many days a week you aim to ring them. The days you say you talked with them yourself, and when you last said so. For each call: its status, transcript, summary, check-in details such as meals, medicines, mood, sleep and concerns, translations of the summary and worries, which line of the transcript says each worry and which one is for the family, the questions you ask Asha to put to them and the line that answers each, a rolling memory used in later calls, and a link to the recording when one exists. For each prescription or lab report you add: the medicines or test results read from it, by one reader or two, and the reminders you confirm, but not the page itself or its file name. Calls never mark a dose taken. A reply can show as asked, not verified. Please check with your parent. Older reports do not prove a dose was taken. Daily counts of characters sent to Sarvam at your request and of pages read are kept to limit costs.",
  },
  {
    title: "Which services process it",
    text: "Sign-in details and everything listed above are kept in a database run by whoever hosts this copy: a file on their computer, or a Cloudflare D1 database in their account. Passwords are stored only as salted hashes. Piopiy places the phone call and keeps recordings. Sarvam turns speech into text, generates replies, speaks them and translates: check-in notes into your reading language, and whatever you type to have said in their language. A first sentence or a translation you ask to hear is sent to Sarvam to be spoken. If you record a question for Asha, the recording is sent to Sarvam's Dictate API with your family member's name, the name they know you by and the names of their confirmed medicines, so that each is spelled right. This app keeps neither the recording nor what was heard; only the question you confirm. A sentence in their language, yours, your parent's own or a question Asha asked them, is sent to be written in English letters when it is translated for you or when you ask. This app stores none of what you type, hear or have written this way. After every completed call, its transcript, meaning what the parent and the companion said, and the worries in its note are also sent to Sarvam's Decisions API, to find which of the parent's lines says each worry and which one their family would want to hear, and, where you asked Asha a question for them, which of Asha's lines put it and which line answers it. Whoever runs this copy can switch that off, and can switch on a second check during calls, which sends the same service a doubtful sentence before it is spoken, with what the parent had just said. If you add a prescription or lab report, the whole page is sent to Sarvam to be read, including any names on it, and Sarvam may keep it for up to 45 days. A photo of a prescription is also sent to a second model through Sarvam's chat service, with a fixed instruction and nothing else, so that two readings can be compared. The second model has not been tried live yet, and we do not know how long Sarvam keeps that copy. Whoever runs this copy can switch this second reading off. Browser practice uses non-medical instructions only and records no dose state. If they have switched on talking to Asha in the browser, your voice goes to Sarvam Voice Agents, which runs the talk and may keep a recording and a transcript under its own terms; this has not been tried live yet. What was said is then read by our server's sentence check and not stored, and only a count of the day's talks is kept. If the person running this copy turns on the Google Gemini voice, whose words cannot be checked, Google Gemini processes the call instead. Each service has its own terms.",
  },
  {
    title: "Consent",
    text: "Only add people who have agreed to receive these calls, ask them before you add their medical papers, and tell them the call is made by an AI and what you will be able to read afterwards.",
  },
  {
    title: "Deleting",
    text: "You can delete a recording, a prescription, a family member or your whole account from the dashboard. Deleting your account removes it from this app's database, along with your family members, their call records, notes and prescriptions. Deleting one family member stops their calls and hides them, but their records stay in the database, marked as deleted. Neither removes what the services above keep. Ask whoever runs this copy if you need those erased.",
  },
  {
    title: "The demo",
    text: "The demo shows invented people and runs in your browser. It sends nothing to this app's server and forgets what you changed when you reload, unless this copy lets visitors talk to Asha and you choose to.",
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
