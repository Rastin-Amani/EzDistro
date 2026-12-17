<script lang="ts">
	import { Toaster } from "svelte-sonner";
	import AppShell from "$lib/components/app/AppShell.svelte";
	import ConfirmHost from "$lib/components/app/ConfirmHost.svelte";
	import { router } from "$lib/router.svelte";
	import { uiState, shellState } from "$lib/store.svelte";
	import LoginPage from "$lib/pages/LoginPage.svelte";
	import RedirectPage from "$lib/pages/RedirectPage.svelte";
	import Lazy from "$lib/components/app/Lazy.svelte";

	const PAGES = {
		dashboard: () => import("$lib/pages/DashboardPage.svelte"),
		projects: () => import("$lib/pages/ProjectsPage.svelte"),
		project: () => import("$lib/pages/ProjectDetailPage.svelte"),
		topics: () => import("$lib/pages/TopicsPage.svelte"),
		research: () => import("$lib/pages/ResearchRunPage.svelte"),
		campaign: () => import("$lib/pages/DistributionCampaignPage.svelte"),
		campaignOpportunity: () => import("$lib/pages/DistributionOpportunityPage.svelte"),
		article: () => import("$lib/pages/ArticlePage.svelte"),
		workspace: () => import("$lib/pages/ArticleWorkspacePage.svelte"),
		review: () => import("$lib/pages/ArticleReviewPage.svelte"),
		jobs: () => import("$lib/pages/JobsPage.svelte"),
		failed: () => import("$lib/pages/FailedJobsPage.svelte"),
		job: () => import("$lib/pages/JobDetailPage.svelte"),
		schedules: () => import("$lib/pages/SchedulesPage.svelte"),
		workers: () => import("$lib/pages/WorkersPage.svelte"),
		logs: () => import("$lib/pages/LogsPage.svelte"),
		billing: () => import("$lib/pages/BillingPage.svelte"),
		billingReturn: () => import("$lib/pages/BillingReturnPage.svelte"),
		invoice: () => import("$lib/pages/InvoicePage.svelte"),
		notFound: () => import("$lib/pages/NotFoundPage.svelte"),
	};

	type Route =
		| { name: "login" }
		| { name: "redirect"; target: string }
		| { name: "dashboard" }
		| { name: "projects" }
		| { name: "project"; id: string; tab: string }
		| { name: "topics"; id: string }
		| { name: "research"; id: string; run: string }
		| { name: "campaign"; id: string; campaign: string }
		| { name: "campaignOpportunity"; id: string; campaign: string; opportunity: string }
		| { name: "article"; id: string; article: string }
		| { name: "workspace"; id: string; article: string }
		| { name: "review"; id: string; article: string }
		| { name: "jobs" }
		| { name: "failed" }
		| { name: "job"; id: string }
		| { name: "schedules" }
		| { name: "workers" }
		| { name: "logs" }
		| { name: "billing" }
		| { name: "billingReturn" }
		| { name: "invoice"; id: string }
		| { name: "notFound" };

	function parse(path: string, search: string): Route {
		if (path === "/") return { name: "redirect", target: "/dashboard" };
		if (path === "/login" || path === "/signup") return { name: "login" };
		if (path === "/dashboard") return { name: "dashboard" };
		if (path === "/projects") return { name: "projects" };
		let m = path.match(/^\/projects\/([^/]+)\/topics$/);
		if (m) return { name: "topics", id: decodeURIComponent(m[1]) };
		m = path.match(/^\/projects\/([^/]+)$/);
		if (m) {
			const tab = new URLSearchParams(search).get("tab") || "overview";
			return { name: "project", id: decodeURIComponent(m[1]), tab };
		}
		m = path.match(/^\/projects\/([^/]+)\/tabs\/([^/]+)$/);
		if (m) return { name: "project", id: decodeURIComponent(m[1]), tab: decodeURIComponent(m[2]) };
		m = path.match(/^\/projects\/([^/]+)\/research\/([^/]+)$/);
		if (m) return { name: "research", id: decodeURIComponent(m[1]), run: decodeURIComponent(m[2]) };
		m = path.match(/^\/projects\/([^/]+)\/distribution\/([^/]+)\/opportunities\/([^/]+)$/);
		if (m)
			return {
				name: "campaignOpportunity",
				id: decodeURIComponent(m[1]),
				campaign: decodeURIComponent(m[2]),
				opportunity: decodeURIComponent(m[3]),
			};
		m = path.match(/^\/projects\/([^/]+)\/distribution\/([^/]+)$/);
		if (m)
			return { name: "campaign", id: decodeURIComponent(m[1]), campaign: decodeURIComponent(m[2]) };
		m = path.match(/^\/projects\/([^/]+)\/articles\/([^/]+)\/workspace$/);
		if (m)
			return { name: "workspace", id: decodeURIComponent(m[1]), article: decodeURIComponent(m[2]) };
		m = path.match(/^\/projects\/([^/]+)\/articles\/([^/]+)\/review$/);
		if (m) return { name: "review", id: decodeURIComponent(m[1]), article: decodeURIComponent(m[2]) };
		m = path.match(/^\/projects\/([^/]+)\/articles\/([^/]+)$/);
		if (m) return { name: "article", id: decodeURIComponent(m[1]), article: decodeURIComponent(m[2]) };
		if (path === "/jobs") return { name: "jobs" };
		if (path === "/failed") return { name: "failed" };
		m = path.match(/^\/jobs\/([^/]+)$/);
		if (m) return { name: "job", id: decodeURIComponent(m[1]) };
		if (path === "/schedules") return { name: "schedules" };
		if (path === "/workers") return { name: "workers" };
		if (path === "/logs") return { name: "logs" };
		if (path === "/billing") return { name: "billing" };
		if (path === "/billing/checkout/return") return { name: "billingReturn" };
		m = path.match(/^\/billing\/invoices\/([^/]+)$/);
		if (m) return { name: "invoice", id: decodeURIComponent(m[1]) };
		return { name: "notFound" };
	}

	let route = $derived(parse(router.path, router.search));

	let pageLoader = $derived.by(() => {
		switch (route.name) {
			case "dashboard":
				return PAGES.dashboard;
			case "projects":
				return PAGES.projects;
			case "project":
				return PAGES.project;
			case "topics":
				return PAGES.topics;
			case "research":
				return PAGES.research;
			case "campaign":
				return PAGES.campaign;
			case "campaignOpportunity":
				return PAGES.campaignOpportunity;
			case "article":
				return PAGES.article;
			case "workspace":
				return PAGES.workspace;
			case "review":
				return PAGES.review;
			case "jobs":
				return PAGES.jobs;
			case "failed":
				return PAGES.failed;
			case "job":
				return PAGES.job;
			case "schedules":
				return PAGES.schedules;
			case "workers":
				return PAGES.workers;
			case "logs":
				return PAGES.logs;
			case "billing":
				return PAGES.billing;
			case "billingReturn":
				return PAGES.billingReturn;
			case "invoice":
				return PAGES.invoice;
			default:
				return PAGES.notFound;
		}
	});

	let pageProps: Record<string, any> = $derived.by(() => {
		switch (route.name) {
			case "project":
				return { projectId: route.id, tab: route.tab };
			case "topics":
				return { projectId: route.id };
			case "research":
				return { projectId: route.id, runId: route.run };
			case "campaign":
				return { projectId: route.id, campaignId: route.campaign };
			case "campaignOpportunity":
				return {
					projectId: route.id,
					campaignId: route.campaign,
					opportunityId: route.opportunity,
				};
			case "article":
				return { projectId: route.id, articleId: route.article };
			case "workspace":
				return { projectId: route.id, articleId: route.article };
			case "review":
				return { projectId: route.id, articleId: route.article };
			case "job":
				return { jobId: route.id };
			case "invoice":
				return { invoiceId: route.id };
			default:
				return {};
		}
	});
</script>

{#if uiState.loadingCount > 0}
	<div class="fixed inset-x-0 top-0 z-[100] h-[3px] overflow-hidden bg-primary/12" aria-hidden="true">
		<div class="h-full w-1/3 animate-shimmer rounded-full bg-gradient-to-r from-primary/20 via-primary to-primary"></div>
	</div>
{/if}

{#if route.name === "login"}
	<LoginPage />
{:else if route.name === "redirect"}
	<RedirectPage target={route.target} />
{:else}
	<AppShell context={shellState.context}>
		{#key router.url}
			<div class="motion-safe:animate-page-in">
				<Lazy loader={pageLoader} props={pageProps} />
			</div>
		{/key}
	</AppShell>
{/if}

<ConfirmHost />
<Toaster position="top-right" richColors closeButton duration={4500} />
