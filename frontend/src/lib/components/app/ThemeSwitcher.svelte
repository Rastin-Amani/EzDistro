<script lang="ts">
	import { Monitor, Moon, Sun, Check } from "@lucide/svelte";
	import * as DropdownMenu from "$lib/components/ui/dropdown-menu";
	import { setTheme, theme, type ThemeChoice } from "$lib/theme.svelte";

	const choices: { value: ThemeChoice; label: string; hint: string }[] = [
		{ value: "light", label: "Light", hint: "Paper" },
		{ value: "dark", label: "Dark", hint: "Ink" },
		{ value: "system", label: "Auto", hint: "Match device" },
	];
</script>

<DropdownMenu.Root>
	<DropdownMenu.Trigger>
		{#snippet child({ props })}
			<button
				{...props}
				type="button"
				class="grid size-9 flex-none place-items-center rounded-[10px] text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
				aria-label="Choose theme (dark, light or auto)"
			>
				{#if theme.mode === "dark"}
					<Moon class="size-[1.1rem]" />
				{:else}
					<Sun class="size-[1.1rem]" />
				{/if}
			</button>
		{/snippet}
	</DropdownMenu.Trigger>
	<DropdownMenu.Content align="end" side="top" class="w-48">
		<DropdownMenu.Label>Appearance</DropdownMenu.Label>
		{#each choices as choice (choice.value)}
			<DropdownMenu.Item onSelect={() => setTheme(choice.value)}>
				{#if choice.value === "light"}
					<Sun class="size-4" />
				{:else if choice.value === "dark"}
					<Moon class="size-4" />
				{:else}
					<Monitor class="size-4" />
				{/if}
				<span class="flex-1">{choice.label}</span>
				{#if theme.choice === choice.value}
					<Check class="size-4 text-primary" />
				{/if}
			</DropdownMenu.Item>
		{/each}
	</DropdownMenu.Content>
</DropdownMenu.Root>
