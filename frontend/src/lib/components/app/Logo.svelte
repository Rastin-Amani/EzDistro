<script lang="ts">
	let { class: className = "size-9", boxed = true }: { class?: string; boxed?: boolean } = $props();
</script>

<span
	class={boxed
		? `grid flex-none place-items-center overflow-hidden rounded-lg bg-[#0000ff] text-white ${className}`
		: className}
	aria-hidden="true"
>
	<img
		src="/static/brand/ezdistro/ezdistro-symbol-white.svg"
		alt=""
		class="size-[60%]"
		draggable="false"
	/>
</span>
