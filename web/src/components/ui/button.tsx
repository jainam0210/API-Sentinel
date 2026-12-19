import type { ComponentProps } from 'react'
import { Slot } from '@radix-ui/react-slot'
import { cva, type VariantProps } from 'class-variance-authority'
import { twMerge } from 'tailwind-merge'

const styles = cva('button', {
  variants: { skin: { primary: 'button-primary', danger: 'button-danger', subtle: 'button-subtle' } },
})

export function Button({ asChild, className, skin, type = 'button', ...props }:
  ComponentProps<'button'> & VariantProps<typeof styles> & { asChild?: boolean }) {
  const Component = asChild ? Slot : 'button'
  return <Component className={twMerge(styles({ skin }), className)} type={asChild ? undefined : type} {...props} />
}
