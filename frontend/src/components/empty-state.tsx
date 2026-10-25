import { Card, CardContent } from "@/components/ui/card";
import { ServerCrash, Inbox } from "lucide-react";

export function EmptyState({
  kind,
  apiBase,
}: {
  kind: "down" | "empty";
  apiBase: string;
}) {
  const down = kind === "down";
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-2xl items-center justify-center px-4">
      <Card className="w-full">
        <CardContent className="flex flex-col items-center gap-4 p-10 text-center">
          <div className="rounded-full bg-muted p-3 text-muted-foreground">
            {down ? <ServerCrash className="h-6 w-6" /> : <Inbox className="h-6 w-6" />}
          </div>

          {down ? (
            <>
              <h1 className="text-lg font-semibold">Không kết nối được tới API</h1>
              <p className="text-sm text-muted-foreground">
                Dashboard đang trỏ tới <code className="text-foreground">{apiBase}</code> nhưng không
                phản hồi. Hãy khởi động API rồi tải lại trang.
              </p>
              <pre className="w-full overflow-x-auto rounded-md border border-border bg-muted/50 p-3 text-left text-xs text-muted-foreground">
                docker compose up -d db api
              </pre>
            </>
          ) : (
            <>
              <h1 className="text-lg font-semibold">Chưa có task nào trong DB</h1>
              <p className="text-sm text-muted-foreground">
                API đang chạy nhưng cơ sở dữ liệu chưa có lần chạy nào. Hãy chạy một pentest để sinh
                dữ liệu, rồi tải lại trang.
              </p>
              <pre className="w-full overflow-x-auto rounded-md border border-border bg-muted/50 p-3 text-left text-xs text-muted-foreground">
                docker compose run --rm dream python -m dream.main --goal &quot;...&quot;
              </pre>
            </>
          )}

          <p className="text-xs text-muted-foreground">Tải lại trang sau khi xử lý.</p>
        </CardContent>
      </Card>
    </main>
  );
}
