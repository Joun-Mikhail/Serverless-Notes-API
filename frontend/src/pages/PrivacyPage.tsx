import { Link } from 'react-router'
import { Card } from '../components/ui/Card'
import { useDocumentTitle } from '../hooks/useDocumentTitle'

const ROWS = [
  ['Your account', 'Your e-mail address and your password, in Amazon Cognito. Cognito keeps the password in a form the application cannot read.', 'Until you delete the account.'],
  ['Your notes', 'Title, text, creation and change time, version and your user id, in Amazon DynamoDB.', 'Until you delete the note or the account.'],
  ['Logs of the functions', 'Your user id, the operation, the status and the duration. No title, no text, no token.', '14 days.'],
  ['Access logs of the API', 'Request id, time, route, status, error type and your user id. No IP address.', '14 days.'],
] as const

export function PrivacyPage() {
  useDocumentTitle('Privacy')
  return (
    <main className="mx-auto flex min-h-dvh max-w-2xl flex-col gap-5 bg-canvas px-4 py-10">
      <h1 className="text-xl font-semibold tracking-tight text-fg">Privacy</h1>
      <p className="text-sm text-muted">
        This is the demonstration system of a bachelor thesis. Its data is stored in the AWS region Stockholm
        (eu-north-1). The web pages are delivered by Amazon CloudFront and contain no user data.
      </p>
      {ROWS.map(([title, what, howLong]) => (
        <Card key={title} className="p-4">
          <h2 className="text-base font-semibold text-fg">{title}</h2>
          <p className="mt-1 text-sm text-fg">{what}</p>
          <p className="mt-1 text-sm text-muted">Kept: {howLong}</p>
        </Card>
      ))}
      <Card className="p-4">
        <h2 className="text-base font-semibold text-fg">How to delete your data</h2>
        <p className="mt-1 text-sm text-fg">
          Open Settings and choose “Delete account”. This removes your notes and your account. You must have
          signed in during the last 10 minutes. An access token that was already issued, for example on a second
          device, stays valid for up to 60 minutes and can still write a note. Log entries disappear after 14 days.
        </p>
      </Card>
      <p className="text-sm">
        <Link to="/" className="underline underline-offset-2">
          Back to the application
        </Link>
      </p>
    </main>
  )
}
