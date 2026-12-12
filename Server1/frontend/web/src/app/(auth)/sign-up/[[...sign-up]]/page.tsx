import { SignUp } from "@clerk/nextjs";

export default function SignUpPage() {
  return (
    <div>
      <h1>Sign Up</h1>
      <p className="muted">Create an account to start and monitor Subutai runs.</p>
      <div className="auth-embed">
        <SignUp forceRedirectUrl="/overview" signInUrl="/sign-in" />
      </div>
    </div>
  );
}
