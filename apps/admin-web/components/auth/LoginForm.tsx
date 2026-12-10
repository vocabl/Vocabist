'use client';

import { useState } from 'react';
import { useRouter } from 'next/navigation';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { Lock, Mail } from 'lucide-react';
import { Button, Field, Input } from '@/components/ui/primitives';
import { ApiError, request } from '@/lib/client/api';
import { loginSchema, type LoginValues } from '@/lib/client/login-schema';

export function LoginForm({ next, notice }: { next: string; notice: string | null }) {
  const router = useRouter();
  const [error, setError] = useState<string | null>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<LoginValues>({ resolver: zodResolver(loginSchema) });

  const onSubmit = async (values: LoginValues) => {
    setError(null);
    try {
      await request('/api/auth/login', { method: 'POST', body: values });
      router.replace(next);
      router.refresh();
    } catch (e) {
      if (e instanceof ApiError && e.code === 'not_admin') router.replace('/unauthorized');
      else setError(e instanceof Error ? e.message : 'Sign-in failed. Try again.');
    }
  };

  return (
    <form onSubmit={handleSubmit(onSubmit)} noValidate className="space-y-4" aria-describedby={error ? 'login-error' : undefined}>
      {notice ? <p className="rounded-lg bg-brand-soft px-3 py-2 text-sm text-brand" role="status">{notice}</p> : null}
      {error ? <p id="login-error" className="rounded-lg bg-danger-soft px-3 py-2 text-sm text-on-danger-soft" role="alert">{error}</p> : null}
      <Field label="Email" htmlFor="email" error={errors.email?.message}>
        <div className="relative">
          <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" aria-hidden />
          <Input id="email" type="email" autoComplete="username" className="pl-9" aria-invalid={!!errors.email} {...register('email')} />
        </div>
      </Field>
      <Field label="Password" htmlFor="password" error={errors.password?.message}>
        <div className="relative">
          <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" aria-hidden />
          <Input id="password" type="password" autoComplete="current-password" className="pl-9" aria-invalid={!!errors.password} {...register('password')} />
        </div>
      </Field>
      <Button type="submit" className="w-full" loading={isSubmitting}>Sign in</Button>
      <p className="text-center text-xs text-muted">Only Vocabist administrators can sign in. Use your existing Vocabist account.</p>
    </form>
  );
}
