export type ConfirmOptions = {
	title: string;
	description?: string;
	confirmLabel?: string;
	cancelLabel?: string;
	destructive?: boolean;
};

type Pending = ConfirmOptions & { resolve: (ok: boolean) => void };

export const confirmState = $state<{ current: Pending | null }>({ current: null });

export function confirmDialog(options: ConfirmOptions): Promise<boolean> {
	if (confirmState.current) confirmState.current.resolve(false);
	return new Promise((resolve) => {
		confirmState.current = {
			title: options.title,
			description: options.description,
			confirmLabel: options.confirmLabel ?? "Confirm",
			cancelLabel: options.cancelLabel ?? "Cancel",
			destructive: options.destructive ?? false,
			resolve,
		};
	});
}

export function settleConfirm(ok: boolean) {
	const pending = confirmState.current;
	confirmState.current = null;
	pending?.resolve(ok);
}
