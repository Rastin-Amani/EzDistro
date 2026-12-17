<script lang="ts">
	let { class: className = "size-9", boxed = true }: { class?: string; boxed?: boolean } = $props();
</script>

<span
	class={boxed
		? `relative grid flex-none place-items-center overflow-hidden rounded-[11px] bg-[#0000ff] text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.25),0_8px_18px_-8px_var(--glow-primary)] ${className}`
		: className}
	aria-hidden="true"
>
	<img
		src="/static/brand/ezdistro/ezdistro-symbol-white.svg"
		alt=""
		class="relative size-[60%]"
		draggable="false"
	/>
</span>
