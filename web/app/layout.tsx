import type { Metadata } from 'next';
import './globals.css';

export const metadata: Metadata = {
  title: 'askledger',
  description: 'Safe text-to-SQL for ERP data',
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
