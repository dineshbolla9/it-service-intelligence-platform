import Link from "next/link";

export default function AuthCard({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="narrow">
      <p><Link href="/" className="muted">IT Service Intelligence</Link></p>
      <div className="card">
        <h1>{title}</h1>
        {children}
      </div>
    </div>
  );
}
