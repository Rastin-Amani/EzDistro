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
		class={`group relative flex items-center gap-3 rounded-[11px] px-3 py-2.5 text-sm transition-all duration-150 ${
			active
				? "bg-primary/10 font-semibold text-foreground"
				: "font-medium text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-foreground"
		}`}
	>
		{#if active}
			<span class="absolute inset-y-2 start-0 w-[3px] rounded-full bg-primary" aria-hidden="true"></span>
		{/if}
		<item.icon
			class={`size-[1.1rem] flex-none transition-colors ${active ? "text-primary" : "text-muted-foreground group-hover:text-foreground"}`}
			strokeWidth={active ? 2.1 : 1.7}
		/>
		<span class="truncate">{item.label}</span>
	</a>
{/snippet}

<a
	href="#main-content"
	class="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-[100] focus:rounded-[11px] focus:bg-primary focus:px-3.5 focus:py-2 focus:text-sm focus:font-semibold focus:text-primary-foreground focus:shadow-[var(--shadow-pop)]"
>Skip to content</a>

<div class="flex min-h-dvh">
	<aside
		class="fixed inset-y-0 start-0 z-30 hidden w-[17rem] flex-col border-e border-sidebar-border bg-sidebar/92 backdrop-blur-xl md:flex"
		aria-label="Primary navigation"
	>
		<div
			class="pointer-events-none absolute inset-x-0 top-0 h-64 bg-[radial-gradient(80%_100%_at_25%_0%,color-mix(in_oklab,var(--primary)_13%,transparent),transparent_72%)]"
			aria-hidden="true"
		></div>

		<div class="relative flex h-[4.5rem] flex-none items-center gap-3 px-5">
			<a href="/dashboard" class="flex min-w-0 items-center gap-3 rounded-xl" aria-label="EzDistro — Home">
				<Logo class="size-10" />
				<span class="flex min-w-0 flex-col">
					<span class="truncate text-[0.95rem] font-extrabold leading-tight tracking-[-0.025em]">{appName}</span>
					<span class="mt-0.5 truncate mono-label text-[0.6rem] text-muted-foreground">Content engine</span>
				</span>
			</a>
		</div>

		<nav class="relative min-w-0 flex-1 overflow-y-auto px-3.5 pb-4" aria-label="Main menu">
			{#each sections as section (section.label)}
				<p class="px-3 pb-2 pt-5 mono-label text-[0.625rem] text-muted-foreground/85">{section.label}</p>
				<ul class="flex flex-col gap-0.5">
					{#each section.items as item (item.href)}
						<li>{@render navLink(item, isActive(item.href, item.alias))}</li>
					{/each}
				</ul>
			{/each}
		</nav>

		<div class="relative flex-none space-y-3 border-t border-sidebar-border px-4 py-4">
			{#if hasProjects === false}
				<div class="rounded-2xl border border-dashed border-border bg-muted/40 p-3">
					<p class="px-0.5 pb-2 text-xs leading-relaxed text-muted-foreground">Add your first website to start planning content.</p>
					<Button href="/projects" size="sm" class="w-full">
						<Plus class="size-4" />
						New website
					</Button>
				</div>
			{/if}

			<div class="flex items-center gap-1 rounded-[13px] border border-sidebar-border bg-card/75 p-1.5 shadow-[var(--shadow-card)]">
				<ThemeSwitcher />
				{#if user}
					<AccountMenu {user} />
				{/if}
			</div>
			{#if appVersion}
				<p class="px-1 font-mono text-[0.65rem] tracking-[0.06em] text-muted-foreground/70">v{appVersion}</p>
			{/if}
		</div>
	</aside>

	<Sheet.Root bind:open={mobileOpen}>
		<Sheet.Content side="left" class="w-[18.5rem] gap-0 border-e border-sidebar-border bg-sidebar p-0 sm:max-w-[18.5rem]">
			<Sheet.Header class="flex h-[4.5rem] flex-row items-center gap-3 border-b border-sidebar-border px-5 pe-12">
				<Logo class="size-10" />
				<Sheet.Title class="truncate text-[0.95rem] font-extrabold tracking-[-0.025em]">{appName}</Sheet.Title>
			</Sheet.Header>
			<nav class="flex-1 overflow-y-auto px-3.5 pb-6" aria-label="Main menu">
				{#each sections as section (section.label)}
					<p class="px-3 pb-2 pt-5 mono-label text-[0.625rem] text-muted-foreground/85">{section.label}</p>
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

	<div class="flex min-h-dvh min-w-0 flex-1 flex-col md:ps-[17rem]">
		<header class="sticky top-0 z-30 flex h-[calc(3.75rem_+_env(safe-area-inset-top))] items-center justify-between gap-3 border-b border-border bg-background/80 px-3 pt-[env(safe-area-inset-top)] backdrop-blur-xl md:hidden">
			<div class="flex min-w-0 items-center gap-1.5">
				<Button
					variant="ghost"
					size="icon-sm"
					class="flex-none"
					aria-label="Open navigation menu"
					onclick={() => (mobileOpen = true)}
				>
					<MenuIcon class="size-[1.15rem]" />
				</Button>
				<a href="/dashboard" class="flex min-w-0 items-center gap-2 rounded-xl" aria-label="EzDistro — Home">
					<Logo class="size-8" />
					<span class="truncate text-[0.9375rem] font-extrabold tracking-[-0.025em]">{appName}</span>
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
			class="mx-auto w-full max-w-[82rem] flex-1 px-4 pb-28 pt-6 sm:px-7 sm:pt-9 md:px-9 md:pb-14 lg:px-12 lg:pt-11"
		>
			{@render children()}
		</main>
	</div>

	<nav
		class="fixed inset-x-3 bottom-3 z-40 grid grid-cols-4 items-center gap-0.5 rounded-[20px] border border-border/80 bg-card/88 p-1.5 text-foreground shadow-[var(--shadow-pop)] backdrop-blur-xl md:hidden"
		style="margin-bottom: env(safe-area-inset-bottom);"
		aria-label="Main menu"
	>
		{#each dock as item (item.href)}
			{@const active = isActive(item.href, item.alias)}
			<a
				href={item.href}
				data-nav={item.href}
				aria-current={active ? "page" : undefined}
				class={`flex flex-col items-center gap-1 rounded-[14px] px-1 py-2 text-[0.65rem] font-semibold transition-colors ${
					active ? "bg-primary/10 text-primary" : "text-muted-foreground hover:bg-muted hover:text-foreground"
				}`}
			>
				<item.icon class="size-[1.25rem]" strokeWidth={active ? 2.15 : 1.7} />
				<span>{item.label}</span>
			</a>
		{/each}
	</nav>
</div>
