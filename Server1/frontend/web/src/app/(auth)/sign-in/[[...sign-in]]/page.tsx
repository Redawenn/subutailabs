import { SignIn } from "@clerk/nextjs";

export default function SignInPage() {
  return (
    <div>
      <h1>Sign In</h1>
      <p className="muted">Authenticate to access overview, runs, and run creation.</p>
      <div className="auth-embed">
        <SignIn forceRedirectUrl="/overview" signUpUrl="/sign-up" />
      </div>
    </div>
  );
}
