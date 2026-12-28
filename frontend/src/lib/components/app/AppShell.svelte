<script lang="ts">
	import type { Snippet } from "svelte";
	import {
		LayoutDashboard,
		Globe,
		CalendarClock,
		Clock,
		Cpu,
		ScrollText,
		CreditCard,
		Plus,
		Menu as MenuIcon,
	} from "@lucide/svelte";
	import { Button } from "$lib/components/ui/button";
	import * as Sheet from "$lib/components/ui/sheet";
	import { router } from "$lib/router.svelte";
	import Logo from "./Logo.svelte";
	import ThemeSwitcher from "./ThemeSwitcher.svelte";
	import AccountMenu from "./AccountMenu.svelte";

	let { context = {}, children }: { context?: Record<string, any>; children: Snippet } = $props();

	const sections = [
		{
			label: "Workspace",
			items: [
				{ href: "/dashboard", label: "Overview", icon: LayoutDashboard },
				{ href: "/projects", label: "Websites", icon: Globe },
			],
		},
		{
			label: "Operations",
			items: [
				{ href: "/jobs", label: "Activity", icon: CalendarClock, alias: "/failed" },
				{ href: "/schedules", label: "Automation", icon: Clock },
				{ href: "/workers", label: "Workers", icon: Cpu },
				{ href: "/logs", label: "Events", icon: ScrollText, alias: "/events" },
			],
		},
		{
			label: "Account",
			items: [{ href: "/billing", label: "Plan & billing", icon: CreditCard }],
		},
	];

	type NavItem = (typeof sections)[number]["items"][number];

	function isActive(href: string, alias?: string): boolean {
		const path = router.path;
		if (path === href) return true;
		if (href === "/dashboard") return false;
		if (path.startsWith(href)) return true;
		if (alias && path.startsWith(alias)) return true;
		return false;
	}

	const dock = [
		{ href: "/dashboard", label: "Overview", icon: LayoutDashboard },
		{ href: "/projects", label: "Websites", icon: Globe },
		{ href: "/jobs", label: "Activity", icon: CalendarClock, alias: "/failed" },
		{ href: "/schedules", label: "Automation", icon: Clock },
	];

	let mobileOpen = $state(false);

	let appName = $derived(String(context?.appName || (globalThis as any).__EZ_BOOT__?.appName || "EzDistro"));
	let user = $derived(context?.user ?? (globalThis as any).__EZ_BOOT__?.user ?? null);
	let hasProjects = $derived(context?.has_projects);
	let appVersion = $derived(String((globalThis as any).__EZ_BOOT__?.appVersion || ""));
</script>

{#snippet navLink(item: NavItem, active: boolean)}
	<a
		href={item.href}
		data-nav={item.href}
		onclick={() => (mobileOpen = false)}
		aria-current={active ? "page" : undefined}
		class={`group flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors duration-100 ${
			active
				? "bg-primary/10 font-semibold text-foreground"
				: "font-medium text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-foreground"
		}`}
	>
		<item.icon
			class={`size-[1.05rem] flex-none ${active ? "text-primary" : "text-muted-foreground group-hover:text-foreground"}`}
			strokeWidth={active ? 2 : 1.75}
		/>
		<span class="truncate">{item.label}</span>
	</a>
{/snippet}

<a
	href="#main-content"
	class="fixed start-3 top-3 z-[100] -translate-y-24 rounded-lg bg-primary px-3.5 py-2 text-sm font-semibold text-primary-foreground shadow-[var(--shadow-pop)] transition-transform focus:translate-y-0"
>Skip to content</a>

<div class="flex min-h-dvh">
	<aside
		class="fixed inset-y-0 start-0 z-30 hidden w-[15rem] flex-col border-e border-sidebar-border bg-sidebar md:flex"
		aria-label="Primary navigation"
	>
		<div class="flex h-16 flex-none items-center px-4">
			<a href="/dashboard" class="flex min-w-0 items-center gap-2.5 rounded-lg" aria-label={`${appName} — Home`}>
				<Logo class="size-9" />
				<span class="truncate text-[0.9375rem] font-bold tracking-[-0.025em]">{appName}</span>
			</a>
		</div>

		<nav class="min-w-0 flex-1 overflow-y-auto px-3 pb-4" aria-label="Main menu">
			{#each sections as section (section.label)}
				<p class="px-3 pb-1.5 pt-4 mono-label text-muted-foreground">{section.label}</p>
				<ul class="flex flex-col gap-0.5">
					{#each section.items as item (item.href)}
						<li>{@render navLink(item, isActive(item.href, item.alias))}</li>
					{/each}
				</ul>
			{/each}
		</nav>

		<div class="flex flex-none flex-col gap-1 border-t border-sidebar-border px-3 py-3">
			{#if hasProjects === false}
				<div class="mb-2 rounded-lg border border-dashed border-border bg-muted/40 p-3">
					<p class="pb-2 text-xs leading-relaxed text-muted-foreground">Add your first website to start planning content.</p>
					<Button href="/projects" size="sm" class="w-full">
						<Plus class="size-4" />
						New website
					</Button>
				</div>
			{/if}

			<div class="flex items-center gap-0.5">
				<ThemeSwitcher />
				{#if user}
					<AccountMenu {user} />
				{/if}
			</div>
			{#if appVersion}
				<p class="px-2 pt-1 font-mono text-xs text-muted-foreground">v{appVersion}</p>
			{/if}
		</div>
	</aside>

	<Sheet.Root bind:open={mobileOpen}>
		<Sheet.Content side="left" class="w-[17rem] gap-0 border-e border-sidebar-border bg-sidebar p-0 sm:max-w-[17rem]">
			<Sheet.Header class="flex h-16 flex-row items-center gap-2.5 border-b border-sidebar-border px-4 pe-12">
				<Logo class="size-9" />
				<Sheet.Title class="truncate text-[0.9375rem] font-bold tracking-[-0.025em]">{appName}</Sheet.Title>
			</Sheet.Header>
			<nav class="flex-1 overflow-y-auto px-3 pb-6" aria-label="Main menu">
				{#each sections as section (section.label)}
					<p class="px-3 pb-1.5 pt-4 mono-label text-muted-foreground">{section.label}</p>
					<ul class="flex flex-col gap-0.5">
						{#each section.items as item (item.href)}
							<li>{@render navLink(item, isActive(item.href, item.alias))}</li>
						{/each}
					</ul>
				{/each}
			</nav>
			<div class="border-t border-sidebar-border p-4">
				{#if user}
					<div class="flex items-center justify-between gap-2">
						<div class="min-w-0">
							<p class="truncate text-sm font-semibold">{user.name || user.email || "Account"}</p>
							<p class="truncate text-xs text-muted-foreground">{user.email || ""}</p>
						</div>
						<AccountMenu {user} compact />
					</div>
				{:else}
					<Button href="/projects" variant="outline" class="w-full" onclick={() => (mobileOpen = false)}>Manage websites</Button>
				{/if}
			</div>
		</Sheet.Content>
	</Sheet.Root>

	<div class="flex min-h-dvh min-w-0 flex-1 flex-col md:ps-[15rem]">
		<header class="sticky top-0 z-30 flex h-[calc(3.5rem_+_env(safe-area-inset-top))] items-center justify-between gap-2 border-b border-border bg-background px-2 pt-[env(safe-area-inset-top)] md:hidden">
			<div class="flex min-w-0 items-center gap-1">
				<Button
					variant="ghost"
					size="icon"
					class="size-10 flex-none"
					aria-label="Open navigation menu"
					onclick={() => (mobileOpen = true)}
				>
					<MenuIcon class="size-[1.15rem]" />
				</Button>
				<a href="/dashboard" class="flex min-w-0 items-center gap-2 rounded-lg" aria-label={`${appName} — Home`}>
					<Logo class="size-8" />
					<span class="truncate text-[0.9375rem] font-bold tracking-[-0.025em]">{appName}</span>
				</a>
			</div>
			<div class="flex flex-none items-center gap-0.5">
				<ThemeSwitcher />
				{#if user}
					<AccountMenu {user} compact />
				{/if}
			</div>
		</header>

		<main
			id="main-content"
			class="mx-auto w-full max-w-[86rem] flex-1 px-4 pb-28 pt-5 sm:px-6 sm:pt-7 md:px-8 md:pb-12 lg:px-10 lg:pt-8"
		>
			{@render children()}
		</main>
	</div>

	<nav
		class="fixed inset-x-3 bottom-3 z-40 grid grid-cols-4 items-center gap-1 rounded-xl border border-border bg-popover p-1 text-foreground shadow-[var(--shadow-pop)] md:hidden"
		style="margin-bottom: env(safe-area-inset-bottom);"
		aria-label="Main menu"
	>
		{#each dock as item (item.href)}
			{@const active = isActive(item.href, item.alias)}
			<a
				href={item.href}
				data-nav={item.href}
				aria-current={active ? "page" : undefined}
				class={`flex min-h-12 flex-col items-center justify-center gap-1 rounded-lg px-1 py-1.5 text-xs font-semibold transition-colors ${
					active ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:bg-muted hover:text-foreground"
				}`}
			>
				<item.icon class="size-[1.2rem]" strokeWidth={active ? 2.1 : 1.75} />
				<span>{item.label}</span>
			</a>
		{/each}
	</nav>
</div>
