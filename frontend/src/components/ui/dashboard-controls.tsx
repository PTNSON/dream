"use client";

// Adapted from Tremor Raw Select/Toggle v1.0.0 (Apache-2.0).
// Modified for Dream: CSS modules, Phosphor icons, light theme and compact controls.
// Source and license: frontend/THIRD_PARTY_NOTICES.md.
import type { ButtonHTMLAttributes, InputHTMLAttributes } from "react";
import * as SelectPrimitive from "@radix-ui/react-select";
import * as ToggleGroupPrimitive from "@radix-ui/react-toggle-group";
import { CaretDownIcon } from "@phosphor-icons/react/dist/csr/CaretDown";
import { CaretUpIcon } from "@phosphor-icons/react/dist/csr/CaretUp";
import { CheckIcon } from "@phosphor-icons/react/dist/csr/Check";
import { MagnifyingGlassIcon } from "@phosphor-icons/react/dist/csr/MagnifyingGlass";
import styles from "./dashboard-controls.module.css";

type Option = { value: string; label: string; count?: number };

export function DashboardSelect({ label, value, onValueChange, options }: {
  label: string; value: string; onValueChange: (value: string) => void; options: Option[];
}) {
  // Radix reserves the empty string for clearing selection. Keep the public
  // empty-option contract while using a valid item value inside the primitive.
  const emptyValue = "__dream_empty_option__";
  return <SelectPrimitive.Root value={value || emptyValue} onValueChange={next => onValueChange(next === emptyValue ? "" : next)}>
    <SelectPrimitive.Trigger aria-label={label} className={styles.selectTrigger}>
      <SelectPrimitive.Value>{options.find(option => option.value === value)?.label}</SelectPrimitive.Value>
      <SelectPrimitive.Icon asChild><CaretDownIcon size={14} weight="bold" aria-hidden="true" /></SelectPrimitive.Icon>
    </SelectPrimitive.Trigger>
    <SelectPrimitive.Portal>
      <SelectPrimitive.Content className={styles.selectContent} position="popper" sideOffset={6} collisionPadding={12}>
        <SelectPrimitive.ScrollUpButton className={styles.scrollButton}><CaretUpIcon size={14} aria-hidden="true" /></SelectPrimitive.ScrollUpButton>
        <SelectPrimitive.Viewport className={styles.selectViewport}>
          {options.map(option => <SelectPrimitive.Item key={option.value} value={option.value || emptyValue} className={styles.selectItem}>
            <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
            <SelectPrimitive.ItemIndicator><CheckIcon size={15} weight="bold" aria-hidden="true" /></SelectPrimitive.ItemIndicator>
          </SelectPrimitive.Item>)}
        </SelectPrimitive.Viewport>
        <SelectPrimitive.ScrollDownButton className={styles.scrollButton}><CaretDownIcon size={14} aria-hidden="true" /></SelectPrimitive.ScrollDownButton>
      </SelectPrimitive.Content>
    </SelectPrimitive.Portal>
  </SelectPrimitive.Root>;
}

export function DashboardFilters({ label, value, onValueChange, options, segmented = false }: {
  label: string; value: string; onValueChange: (value: string) => void; options: Option[]; segmented?: boolean;
}) {
  return <ToggleGroupPrimitive.Root type="single" aria-label={label} value={value}
    onValueChange={next => { if (next) onValueChange(next); }}
    className={segmented ? styles.segmented : styles.filters}>
    {options.map(option => <ToggleGroupPrimitive.Item className={styles.filterItem} key={option.value} value={option.value}>
      {option.label}{option.count !== undefined && <span className={styles.count}>{option.count}</span>}
    </ToggleGroupPrimitive.Item>)}
  </ToggleGroupPrimitive.Root>;
}

export function DashboardButton({ className = "", type = "button", ...props }: ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type={type} className={`${styles.button} ${className}`} {...props} />;
}

export function DashboardSearch(props: InputHTMLAttributes<HTMLInputElement>) {
  return <div className={styles.search}>
    <MagnifyingGlassIcon size={16} weight="bold" aria-hidden="true" />
    <input type="search" {...props} />
  </div>;
}
