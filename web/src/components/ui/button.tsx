import type { ComponentProps } from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva } from 'class-variance-authority'
import { twMerge } from 'tailwind-merge'

const styles = cva('inline-flex items-center rounded-md px-3 py-2 text-sm font-medium transition-colors hover:bg-slate-100 aria-[current=page]:bg-teal-50 aria-[current=page]:text-teal-800')

export function Button({ asChild, className, ...props }: ComponentProps<'button'> & { asChild?: boolean }) {
  const Component = asChild ? Slot : 'button'
  return <Component className={twMerge(styles(), className)} {...props} />
}
