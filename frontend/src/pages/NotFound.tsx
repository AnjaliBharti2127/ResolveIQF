import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <div className="mx-auto max-w-md px-6 py-24 text-center">
      <p className="font-mono text-xs text-muted">404</p>
      <h1 className="mt-2 text-lg font-semibold">There's nothing at this address.</h1>
      <p className="mt-2 text-[13px] text-muted">The link may be old, or the item may belong to another organisation.</p>
      <Link to="/app" className="mt-6 inline-block text-[13px] text-teal hover:underline">Go to overview</Link>
    </div>
  );
}
