import Link from "next/link";

export function NamasteHeartLogo({ size = 24, stroke = "white" }: { size?: number; stroke?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={stroke}
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M19.5 13.572L12 21l-7.5-7.428A5 5 0 1 1 12 6.006a5 5 0 1 1 7.5 7.566z" />
      <path d="M12 15V9" />
      <path d="M12 15C10 13.5 8.5 11.5 8.5 9.5C8.5 7.5 10.5 7 12 7" />
      <path d="M12 15C14 13.5 15.5 11.5 15.5 9.5C15.5 7.5 13.5 7 12 7" />
    </svg>
  );
}

export function Brand({ href = "/" }: { href?: string }) {
  return (
    <Link href={href} className="inline-flex min-h-11 items-center gap-2 rounded-lg">
      <span className="flex size-9 items-center justify-center rounded-xl bg-brand-navy">
        <NamasteHeartLogo size={20} />
      </span>
      <span className="text-lg font-extrabold tracking-tight text-brand-navy">NamasteParent</span>
    </Link>
  );
}
