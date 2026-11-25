"use client";

/**
 * /studio-import: opened by the "Mở editor" button of ViralForge Web Studio.
 *
 * Reads the clip manifest of one Studio video, downloads the clips, creates a fresh OpenCut project, lays the clips
 * on the timeline one after another in scene order, then opens the normal OpenCut editor on that project.
 *
 * Link format (the Studio session token travels in the URL fragment, which is never sent to a server):
 *   http://localhost:3100/studio-import#api=http://localhost:8765&project=15&token=<studio session token>
 *
 * Copy this file to apps/web/src/app/studio-import/page.tsx of an OpenCut checkout (see README.md).
 */

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { EditorCore } from "@/core";
import { processMediaAssets } from "@/media/processing";
import { buildElementFromMedia } from "@/timeline/element-utils";
import { mediaTimeFromSeconds } from "@/wasm";

interface ManifestClip {
	scene: number;
	name: string;
	url: string;
	kind: "trimmed" | "raw";
	duration_sec: number;
	label: string;
}

interface Manifest {
	title: string;
	ready: boolean;
	missing_scenes: number[];
	clips: ManifestClip[];
}

function readParams(): { api: string; project: string; token: string } {
	const raw = window.location.hash.replace(/^#/, "");
	const params = new URLSearchParams(raw);
	// remove the token from the address bar and the browser history right away
	window.history.replaceState(null, "", window.location.pathname);
	return {
		api: (params.get("api") || "").replace(/\/+$/, ""),
		project: params.get("project") || "",
		token: params.get("token") || "",
	};
}

export default function StudioImportPage() {
	const router = useRouter();
	const started = useRef(false);
	const [message, setMessage] = useState("Đang chuẩn bị...");
	const [error, setError] = useState<string | null>(null);

	useEffect(() => {
		if (started.current) return;
		started.current = true;

		const run = async () => {
			const { api, project, token } = readParams();
			if (!api || !project || !token) {
				throw new Error("Thiếu thông tin từ Web Studio. Hãy mở editor bằng nút «Mở editor» trong Web Studio.");
			}
			const headers = { Authorization: `Bearer ${token}` };

			setMessage("Đang đọc danh sách clip từ Web Studio...");
			const res = await fetch(`${api}/api/projects/${encodeURIComponent(project)}/editor-manifest`, { headers });
			if (!res.ok) {
				throw new Error(res.status === 401 ? "Phiên đăng nhập Web Studio đã hết hạn. Đăng nhập lại rồi mở editor lần nữa." : `Web Studio trả lỗi ${res.status}.`);
			}
			const manifest: Manifest = (await res.json()).manifest;
			if (!manifest.ready || manifest.clips.length === 0) {
				throw new Error(
					manifest.missing_scenes.length
						? `Video chưa đủ clip: còn thiếu cảnh ${manifest.missing_scenes.join(", ")}.`
						: "Video chưa có clip nào.",
				);
			}

			const editor = EditorCore.getInstance();
			setMessage("Đang tạo dự án OpenCut...");
			const projectId = await editor.project.createNewProject({ name: manifest.title || "ViralForge" });

			let cursor = 0;
			for (const [index, clip] of manifest.clips.entries()) {
				setMessage(`Đang nạp clip ${index + 1}/${manifest.clips.length}...`);
				const media = await fetch(`${api}${clip.url}`, { headers });
				if (!media.ok) throw new Error(`Không tải được clip cảnh ${clip.scene} (lỗi ${media.status}).`);
				const file = new File([await media.blob()], clip.name, { type: "video/mp4" });

				const processed = await processMediaAssets({ files: [file], onProgress: () => {} });
				const asset = await editor.media.addMediaAsset({ projectId, asset: processed[0] });
				if (!asset) throw new Error(`Không lưu được clip cảnh ${clip.scene} vào trình duyệt.`);

				const seconds = asset.duration ?? clip.duration_sec;
				const element = buildElementFromMedia({
					mediaId: asset.id,
					mediaType: asset.type,
					name: clip.label || clip.name,
					duration: mediaTimeFromSeconds({ seconds }),
					startTime: mediaTimeFromSeconds({ seconds: cursor }),
				});
				editor.timeline.insertElement({ element, placement: { mode: "auto" } });
				cursor += seconds;
			}

			setMessage("Đang lưu dự án...");
			await editor.project.saveCurrentProject();
			router.replace(`/editor/${projectId}`);
		};

		run().catch((err: unknown) => {
			console.error(err);
			setError(err instanceof Error ? err.message : String(err));
		});
	}, [router]);

	return (
		<div className="bg-background flex h-screen w-screen items-center justify-center p-6">
			<div className="max-w-md text-center">
				<h1 className="mb-2 text-lg font-semibold">Nhập video từ ViralForge Studio</h1>
				{error ? (
					<p className="text-destructive text-sm">{error}</p>
				) : (
					<p className="text-muted-foreground text-sm">{message}</p>
				)}
			</div>
		</div>
	);
}
